"""OpenGL 3D chessboard view."""

from __future__ import annotations

import array
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

import chess
from PyQt6 import sip
from PyQt6.QtCore import Qt, QEvent, QPoint
from PyQt6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFont,
    QImage,
    QMatrix4x4,
    QMouseEvent,
    QOpenGLContext,
    QPainter,
    QSurfaceFormat,
    QWheelEvent,
)
from PyQt6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLFramebufferObject,
    QOpenGLFunctions_2_0,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
)
from PyQt6.QtOpenGLWidgets import QOpenGLWidget
from PyQt6.QtWidgets import QApplication, QWidget

from app.services.chessboard_3d_scene import (
    MeshBuffers,
    OrbitCamera,
    arrows_from_config,
    board_3d_config,
    build_arrow_mesh,
    build_board_top_mesh,
    build_coordinate_mesh,
    build_disk_mesh,
    build_frame_mesh,
    build_ribbon_mesh,
    build_square_mesh,
    camera_from_config,
    coordinate_labels,
    iter_drawn_pieces,
    look_at_matrix,
    multiply_matrices,
    perspective_matrix,
    piece_model_filename,
    piece_model_matrix,
    piece_yaw_degrees,
    planar_shadow_matrix,
    interpolate_rgb,
    rgb_from_config,
    sample_trajectory_segment,
    shadows_from_config,
    square_center,
    square_center_for_square,
    trajectories_from_config,
    trajectory_fade_factor,
    translation_matrix,
)
from app.services.glb_mesh_loader import GlbMesh, load_glb_mesh
from app.services.logging_service import LoggingService
from app.utils.path_resolver import get_app_resource_path


_GL_FLOAT = 0x1406
_GL_TRIANGLES = 0x0004
_GL_UNSIGNED_INT = 0x1405
_GL_DEPTH_TEST = 0x0B71
_GL_COLOR_BUFFER_BIT = 0x00004000
_GL_DEPTH_BUFFER_BIT = 0x00000100
_GL_TEXTURE0 = 0x84C0
_GL_TEXTURE1 = 0x84C1
_GL_LEQUAL = 0x0203
_GL_BLEND = 0x0BE2
_GL_SRC_ALPHA = 0x0302
_GL_ONE_MINUS_SRC_ALPHA = 0x0303
_GL_TEXTURE_2D = 0x0DE1
_GL_CULL_FACE = 0x0B44
_COORDINATE_GLYPHS = "abcdefgh12345678"
_VERTEX_STRIDE_FLOATS = 12
# Keep wrappers alive if their GL context is already gone. Destroying them later
# from Python GC crashes in QOpenGLTexture::~QOpenGLTexture().
_ORPHANED_GL_OBJECTS: list[Any] = []


def _gl_context_ptr(context: Optional[QOpenGLContext]) -> Optional[int]:
    if context is None:
        return None
    try:
        return int(sip.unwrapinstance(context))
    except Exception:
        return id(context)

_VERTEX_SHADER = """
#version 120
attribute vec3 a_pos;
attribute vec3 a_nrm;
attribute vec2 a_uv;
attribute vec4 a_tan;
uniform mat4 u_mvp;
uniform mat4 u_model;
varying vec3 v_n;
varying vec3 v_t;
varying vec3 v_b;
varying vec3 v_world;
varying vec2 v_uv;
void main() {
    mat3 model = mat3(u_model);
    v_n = model * a_nrm;
    v_t = model * a_tan.xyz;
    v_b = cross(v_n, v_t) * a_tan.w;
    v_world = (u_model * vec4(a_pos, 1.0)).xyz;
    v_uv = a_uv;
    gl_Position = u_mvp * vec4(a_pos, 1.0);
}
"""

_FRAGMENT_SHADER = """
#version 120
varying vec3 v_n;
varying vec3 v_t;
varying vec3 v_b;
varying vec3 v_world;
varying vec2 v_uv;
uniform vec3 u_color;
uniform vec3 u_light_dir;
uniform vec3 u_fill_dir;
uniform vec3 u_eye;
uniform float u_ambient;
uniform float u_diffuse;
uniform float u_fill;
uniform float u_hemisphere;
uniform float u_specular;
uniform float u_shininess;
uniform float u_rim;
uniform float u_rim_power;
uniform sampler2D u_tex;
uniform sampler2D u_norm;
uniform int u_use_tex;
uniform int u_use_norm;
uniform int u_use_alpha;
uniform int u_unlit;
uniform float u_alpha_cutoff;
uniform float u_opacity;
uniform int u_screen_uv;
uniform vec2 u_viewport;
void main() {
    vec3 n = normalize(v_n);
    if (u_use_norm == 1) {
        vec3 t = normalize(v_t - n * dot(n, v_t));
        vec3 b = normalize(v_b);
        vec3 nm = texture2D(u_norm, v_uv).xyz * 2.0 - 1.0;
        // glTF +Y points toward the top of the image. The bitangent follows
        // increasing V, which runs down the image, so the sampled Y is reversed.
        nm.y = -nm.y;
        n = normalize(t * nm.x + b * nm.y + n * nm.z);
    }
    vec3 key = normalize(-u_light_dir);
    vec3 fill = normalize(-u_fill_dir);
    float key_d = max(dot(n, key), 0.0);
    float fill_d = max(dot(n, fill), 0.0);
    float hemi = clamp(n.y * 0.5 + 0.5, 0.0, 1.0);
    float shade = u_ambient + u_diffuse * key_d + u_fill * fill_d + u_hemisphere * hemi;
    vec3 view = normalize(u_eye - v_world);
    vec3 half_vec = normalize(key + view);
    float spec = pow(max(dot(n, half_vec), 0.0), u_shininess) * u_specular * key_d;
    float rim = pow(1.0 - max(dot(n, view), 0.0), u_rim_power) * u_rim;
    vec3 base = u_color;
    float alpha = 1.0;
    if (u_use_tex == 1) {
        vec2 uv = v_uv;
        if (u_screen_uv == 1) {
            uv = gl_FragCoord.xy / u_viewport;
        }
        vec4 tex = texture2D(u_tex, uv);
        if (u_use_alpha == 1 && tex.a < u_alpha_cutoff) {
            discard;
        }
        base = tex.rgb;
        alpha = tex.a;
    }
    if (u_unlit == 1) {
        gl_FragColor = vec4(base * u_color, alpha * u_opacity);
        return;
    }
    gl_FragColor = vec4(clamp(base * shade + vec3(spec + rim), 0.0, 1.0), u_opacity);
}
"""


@dataclass
class _GpuMesh:
    vbo: QOpenGLBuffer
    ibo: QOpenGLBuffer
    index_count: int
    texture: Optional[QOpenGLTexture] = None
    normal_texture: Optional[QOpenGLTexture] = None


class ChessBoard3DWidget(QOpenGLWidget):
    """Interactive 3D board with code-generated squares and GLB pieces."""

    def __init__(self, config: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.config = config
        self._board = chess.Board()
        self._flipped = False
        self._gl: Optional[QOpenGLFunctions_2_0] = None
        self._program: Optional[QOpenGLShaderProgram] = None
        self._square_mesh: Optional[_GpuMesh] = None
        self._frame_mesh: Optional[_GpuMesh] = None
        self._coordinate_mesh: Optional[_GpuMesh] = None
        self._coordinate_texture: Optional[QOpenGLTexture] = None
        self._fallback_color_texture: Optional[QOpenGLTexture] = None
        self._fallback_normal_texture: Optional[QOpenGLTexture] = None
        self._shadow_fbo: Optional[QOpenGLFramebufferObject] = None
        self._shadow_receiver: Optional[_GpuMesh] = None
        self._arrow_meshes: List[Tuple[_GpuMesh, Tuple[float, float, float]]] = []
        self._arrows: List[Tuple[int, int, Tuple[int, int, int]]] = []
        self._arrows_dirty = True
        self._trajectory_meshes: List[Tuple[_GpuMesh, Tuple[float, float, float]]] = []
        self._trajectories: List[Dict[str, Any]] = []
        self._trajectories_dirty = True
        self._show_coordinates = True
        self._piece_meshes: Dict[str, _GpuMesh] = {}
        self._animating_pieces: List[Tuple[chess.Piece, int, int]] = []
        self._move_anim_progress = 1.0
        self._camera: Optional[OrbitCamera] = None
        self._last_mouse: Optional[QPoint] = None
        self._ready = False
        self._cfg: Dict[str, Any] = {}
        fmt = QSurfaceFormat()
        fmt.setDepthBufferSize(24)
        fmt.setVersion(2, 1)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
        self.setFormat(fmt)
        self.setUpdateBehavior(QOpenGLWidget.UpdateBehavior.NoPartialUpdate)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAutoFillBackground(False)
        self.reload_config()

    def reload_config(self) -> None:
        self.config = self.config or {}
        self._cfg = board_3d_config(self.config)
        samples = int(self._cfg["msaa_samples"])
        if samples > 0:
            fmt = self.format()
            fmt.setSamples(samples)
            self.setFormat(fmt)
        self._camera = camera_from_config(self._cfg)
        self._shadows = shadows_from_config(self._cfg)
        self._arrow_settings = arrows_from_config(self._cfg)
        self._trajectory_settings = trajectories_from_config(self._cfg)
        self._arrows_dirty = True
        self._trajectories_dirty = True
        if self._ready:
            self.makeCurrent()
            self._rebuild_static_meshes()
            self._load_piece_meshes()
            self.doneCurrent()
        self.update()

    def set_board(self, board: chess.Board) -> None:
        self._board = board.copy(stack=False)
        self.update()

    def set_move_animation(
        self,
        pieces: List[Tuple[chess.Piece, int, int]],
        progress: float,
    ) -> None:
        """Slide pieces between squares. Each item is (piece, from_square, to_square)."""
        self._animating_pieces = list(pieces)
        self._move_anim_progress = max(0.0, min(1.0, float(progress)))
        self.update()

    def clear_move_animation(self) -> None:
        if not self._animating_pieces and self._move_anim_progress >= 1.0:
            return
        self._animating_pieces = []
        self._move_anim_progress = 1.0
        self.update()

    def set_flipped(self, flipped: bool) -> None:
        flipped = bool(flipped)
        if flipped == self._flipped:
            return
        self._flipped = flipped
        self._arrows_dirty = True
        self._trajectories_dirty = True
        if self._ready:
            self.makeCurrent()
            self._rebuild_coordinate_mesh()
            self.doneCurrent()
        self.update()

    def set_arrows(self, arrows: List[Tuple[int, int, Tuple[int, int, int]]]) -> None:
        """Show move arrows. Each item is (from_square, to_square, rgb)."""
        cleaned = [
            (int(from_square), int(to_square), (int(color[0]), int(color[1]), int(color[2])))
            for from_square, to_square, color in arrows
        ]
        if cleaned == self._arrows:
            return
        self._arrows = cleaned
        self._arrows_dirty = True
        self.update()

    def set_trajectories(self, trajectories: List[Dict[str, Any]]) -> None:
        """Show positional-plan paths. Each item describes one 2D trajectory overlay."""
        cleaned: List[Dict[str, Any]] = []
        for item in trajectories:
            squares = [int(square) for square in item.get("squares", [])]
            if len(squares) < 2:
                continue
            cleaned.append(
                {
                    "squares": squares,
                    "use_straight": bool(item.get("use_straight", True)),
                    "curve_factor": float(item.get("curve_factor", 0.3)),
                    "color_full": tuple(int(v) for v in item.get("color_full", (0, 100, 255))),
                    "color_faded": tuple(int(v) for v in item.get("color_faded", (100, 150, 255))),
                    "width_start": float(item.get("width_start", 2.0)),
                    "width_end": float(item.get("width_end", 6.0)),
                    "markers_enabled": bool(item.get("markers_enabled", True)),
                    "marker_size": float(item.get("marker_size", 24.0)),
                    "has_start": bool(item.get("has_start", True)),
                }
            )
        if cleaned == self._trajectories:
            return
        self._trajectories = cleaned
        self._trajectories_dirty = True
        self.update()

    def set_show_coordinates(self, show: bool) -> None:
        self._show_coordinates = bool(show)
        self.update()

    def zoom_steps(self, steps: float, *, wheel: bool = False) -> None:
        if self._camera is None:
            return
        self._camera.zoom(steps, wheel=wheel)
        self.update()

    def initializeGL(self) -> None:
        context = QOpenGLContext.currentContext()
        if context is None:
            self._log("3D board: no OpenGL context")
            return
        gl = QOpenGLFunctions_2_0()
        if not gl.initializeOpenGLFunctions():
            self._log("3D board: failed to initialize OpenGL 2.0 functions")
            return
        self._gl = gl
        gl.glEnable(_GL_DEPTH_TEST)
        gl.glDepthFunc(_GL_LEQUAL)
        program = QOpenGLShaderProgram(self)
        if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERTEX_SHADER):
            self._log(f"3D board vertex shader: {program.log()}")
            return
        if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, _FRAGMENT_SHADER):
            self._log(f"3D board fragment shader: {program.log()}")
            return
        program.bindAttributeLocation("a_pos", 0)
        program.bindAttributeLocation("a_nrm", 1)
        program.bindAttributeLocation("a_uv", 2)
        program.bindAttributeLocation("a_tan", 3)
        if not program.link():
            self._log(f"3D board shader link: {program.log()}")
            return
        self._program = program
        self._create_fallback_textures()
        self._rebuild_static_meshes()
        self._load_piece_meshes()
        self._ready = True

    def event(self, event: QEvent) -> bool:
        # PyQt can deliver context destruction after this widget is already gone.
        # DeferredDelete still has a live context, so GL resources can be released.
        if event.type() == QEvent.Type.DeferredDelete:
            self.release_gl()
        return super().event(event)

    def closeEvent(self, event) -> None:
        self.release_gl()
        super().closeEvent(event)

    def release_gl(self) -> None:
        """Release GPU resources while this widget's context can still be made current."""
        self._cleanup_gl()

    def resizeGL(self, w: int, h: int) -> None:
        if self._gl is not None:
            self._gl.glViewport(0, 0, max(1, w), max(1, h))

    def paintGL(self) -> None:
        if not self._ready or self._gl is None or self._program is None or self._camera is None:
            return
        # QPainter on QOpenGLWidget turns depth testing off and leaves it off.
        # Without depth, later meshes overwrite nearer ones and the board looks washed out.
        self._restore_scene_gl_state()
        # Apple's driver validates every sampler as soon as this program is bound.
        self._bind_fallback_textures()
        bg = rgb_from_config(self._cfg["background_color"], self._cfg["background_color"])
        self._gl.glClearColor(bg[0], bg[1], bg[2], 1.0)
        self._gl.glClear(_GL_COLOR_BUFFER_BIT | _GL_DEPTH_BUFFER_BIT)
        aspect = self.width() / max(1, self.height())
        proj = perspective_matrix(
            self._camera.fov_degrees,
            aspect,
            self._camera.near_plane,
            self._camera.far_plane,
        )
        eye = self._camera.eye(self._camera.framed_distance(aspect))
        view = look_at_matrix(eye)
        view_proj = multiply_matrices(proj, view)
        light = self._cfg["light"]
        light_dir = light["direction"]
        fill_dir = light["fill_direction"]
        self._program.bind()
        self._program.setUniformValue("u_tex", 0)
        self._program.setUniformValue("u_norm", 1)
        self._program.setUniformValue("u_light_dir", float(light_dir[0]), float(light_dir[1]), float(light_dir[2]))
        self._program.setUniformValue("u_fill_dir", float(fill_dir[0]), float(fill_dir[1]), float(fill_dir[2]))
        self._program.setUniformValue("u_eye", float(eye[0]), float(eye[1]), float(eye[2]))
        self._program.setUniformValue("u_ambient", float(light["ambient"]))
        self._program.setUniformValue("u_diffuse", float(light["diffuse"]))
        self._program.setUniformValue("u_fill", float(light["fill"]))
        self._program.setUniformValue("u_hemisphere", float(light["hemisphere"]))
        self._program.setUniformValue("u_shininess", float(light["shininess"]))
        self._program.setUniformValue("u_rim_power", float(light["rim_power"]))
        self._board_specular = float(light["board_specular"])
        self._piece_specular = float(light["specular"])
        self._board_rim = float(light["board_rim"])
        self._piece_rim = float(light["rim"])

        geometry = self._cfg["geometry"]
        square_size = float(geometry["square_size"])
        squares = self._cfg["squares"]
        light_color = rgb_from_config(squares["light_color"], squares["light_color"])
        dark_color = rgb_from_config(squares["dark_color"], squares["dark_color"])
        frame_cfg = self._cfg["frame"]
        frame_color = rgb_from_config(frame_cfg["color"], frame_cfg["color"])

        if self._frame_mesh is not None:
            self._draw_mesh(
                self._frame_mesh,
                view_proj,
                _identity(),
                frame_color,
                None,
                None,
                self._board_specular,
                self._board_rim,
            )
        if self._square_mesh is not None:
            for rank in range(8):
                for file_index in range(8):
                    cx, cy, cz = square_center(file_index, rank, square_size, self._flipped)
                    model = translation_matrix(cx, cy, cz)
                    color = light_color if ((file_index + rank) % 2 == 1) else dark_color
                    self._draw_mesh(
                        self._square_mesh,
                        view_proj,
                        model,
                        color,
                        None,
                        None,
                        self._board_specular,
                        self._board_rim,
                    )

        pieces_cfg = self._cfg["pieces"]
        scale = float(pieces_cfg["scale"])
        white_fallback = rgb_from_config(pieces_cfg["white_color"], pieces_cfg["white_color"])
        black_fallback = rgb_from_config(pieces_cfg["black_color"], pieces_cfg["black_color"])

        # Draw projected shadows onto the board first. Depth testing against the
        # squares rejects most of the flattened mesh, which leaves only crescents.
        self._draw_piece_shadows(view_proj, square_size, scale)

        for piece, (cx, cy, cz) in self._drawn_pieces(square_size):
            mesh = self._piece_meshes.get(piece_model_filename(piece))
            if mesh is None:
                continue
            color = white_fallback if piece.color == chess.WHITE else black_fallback
            self._draw_mesh(
                mesh,
                view_proj,
                self._piece_model(piece, cx, cy, cz, scale),
                color,
                mesh.texture,
                mesh.normal_texture,
                self._piece_specular,
                self._piece_rim,
            )
        self._draw_move_arrows(view_proj)
        self._draw_trajectories(view_proj)
        if (
            self._show_coordinates
            and self._coordinate_mesh is not None
            and self._coordinate_texture is not None
        ):
            coords = self._cfg["coordinates"]
            color = rgb_from_config(coords["color"], coords["color"])
            self._gl.glEnable(_GL_BLEND)
            self._gl.glBlendFunc(_GL_SRC_ALPHA, _GL_ONE_MINUS_SRC_ALPHA)
            self._draw_mesh(
                self._coordinate_mesh,
                view_proj,
                _identity(),
                color,
                self._coordinate_texture,
                None,
                0.0,
                0.0,
                use_alpha=True,
                unlit=True,
                alpha_cutoff=float(coords["alpha_cutoff"]),
            )
            self._gl.glDisable(_GL_BLEND)
        self._program.release()
        self._bind_fallback_textures()

    def _cleanup_gl(self) -> None:
        """Destroy GL textures and buffers while the context is still current."""
        if (
            not self._ready
            and not self._piece_meshes
            and self._coordinate_texture is None
            and self._fallback_color_texture is None
            and self._fallback_normal_texture is None
            and self._shadow_fbo is None
        ):
            return
        context = self.context()
        if context is None:
            self._orphan_gl_resources()
            return
        made_current = False
        if _gl_context_ptr(QOpenGLContext.currentContext()) != _gl_context_ptr(context):
            self.makeCurrent()
            made_current = True
        # Theme rebuilds create a new GL context. Destroying against that foreign
        # context leaves the old textures alive until Python GC, which then crashes.
        if _gl_context_ptr(QOpenGLContext.currentContext()) != _gl_context_ptr(context):
            self._orphan_gl_resources()
            return
        try:
            self._destroy_gl_resources()
        finally:
            self._ready = False
            self._gl = None
            self._program = None
            if made_current:
                self.doneCurrent()

    def _orphan_gl_resources(self) -> None:
        """Keep undestroyable GL wrappers alive so GC cannot run their destructors."""
        held: list[Any] = []
        for mesh in list(self._piece_meshes.values()) + [
            self._square_mesh,
            self._frame_mesh,
            self._coordinate_mesh,
            self._shadow_receiver,
        ]:
            if mesh is None:
                continue
            held.extend(
                obj
                for obj in (mesh.texture, mesh.normal_texture, mesh.vbo, mesh.ibo)
                if obj is not None
            )
            mesh.texture = None
            mesh.normal_texture = None
        held.extend(
            obj
            for obj in (
                self._coordinate_texture,
                self._fallback_color_texture,
                self._fallback_normal_texture,
                self._shadow_fbo,
            )
            if obj is not None
        )
        for mesh, _color in list(self._arrow_meshes) + list(self._trajectory_meshes):
            held.extend(
                obj
                for obj in (mesh.vbo, mesh.ibo, mesh.texture, mesh.normal_texture)
                if obj is not None
            )
        _ORPHANED_GL_OBJECTS.extend(held)
        self._piece_meshes = {}
        self._square_mesh = None
        self._frame_mesh = None
        self._coordinate_mesh = None
        self._shadow_receiver = None
        self._arrow_meshes = []
        self._arrows_dirty = True
        self._trajectory_meshes = []
        self._trajectories_dirty = True
        self._coordinate_texture = None
        self._fallback_color_texture = None
        self._fallback_normal_texture = None
        self._shadow_fbo = None
        self._ready = False
        self._gl = None
        self._program = None

    def _delete_gl_wrapper(self, obj: Any) -> None:
        if obj is None:
            return
        try:
            if sip.isdeleted(obj):
                return
        except Exception:
            pass
        sip.delete(obj)

    def _destroy_texture(self, texture: Optional[QOpenGLTexture]) -> None:
        if texture is None:
            return
        texture.destroy()
        # Drop the Python wrapper now. Otherwise GC can run ~QOpenGLTexture after
        # the owning context is already gone.
        self._delete_gl_wrapper(texture)

    def _destroy_buffer(self, buffer: QOpenGLBuffer) -> None:
        if buffer.isCreated():
            buffer.destroy()
        self._delete_gl_wrapper(buffer)

    def _destroy_mesh(self, mesh: Optional[_GpuMesh]) -> None:
        if mesh is None:
            return
        self._destroy_texture(mesh.texture)
        self._destroy_texture(mesh.normal_texture)
        mesh.texture = None
        mesh.normal_texture = None
        self._destroy_buffer(mesh.vbo)
        self._destroy_buffer(mesh.ibo)

    def _destroy_gl_resources(self) -> None:
        for mesh in self._piece_meshes.values():
            self._destroy_mesh(mesh)
        self._piece_meshes = {}
        self._destroy_mesh(self._square_mesh)
        self._destroy_mesh(self._frame_mesh)
        self._destroy_mesh(self._coordinate_mesh)
        self._destroy_mesh(self._shadow_receiver)
        self._clear_arrow_meshes()
        self._clear_trajectory_meshes()
        self._square_mesh = None
        self._frame_mesh = None
        self._coordinate_mesh = None
        self._shadow_receiver = None
        self._destroy_texture(self._coordinate_texture)
        self._destroy_texture(self._fallback_color_texture)
        self._destroy_texture(self._fallback_normal_texture)
        self._coordinate_texture = None
        self._fallback_color_texture = None
        self._fallback_normal_texture = None
        self._delete_gl_wrapper(self._shadow_fbo)
        self._shadow_fbo = None

    def _drawn_pieces(
        self, square_size: float
    ) -> Iterable[Tuple[chess.Piece, Tuple[float, float, float]]]:
        return iter_drawn_pieces(
            self._board,
            self._animating_pieces,
            self._move_anim_progress,
            square_size,
            self._flipped,
        )

    def _piece_model(
        self,
        piece: chess.Piece,
        cx: float,
        cy: float,
        cz: float,
        scale: float,
    ) -> List[float]:
        pieces_cfg = self._cfg["pieces"]
        yaw = piece_yaw_degrees(
            piece,
            self._flipped,
            float(pieces_cfg["knight_yaw_white_degrees"]),
            float(pieces_cfg["knight_yaw_black_degrees"]),
            bool(pieces_cfg["knights_face_left"]),
            float(pieces_cfg["knight_straight_yaw_white_degrees"]),
            float(pieces_cfg["knight_straight_yaw_black_degrees"]),
        )
        return piece_model_matrix(cx, cy, cz, yaw, scale)

    def _clear_arrow_meshes(self) -> None:
        for mesh, _color in self._arrow_meshes:
            self._destroy_mesh(mesh)
        self._arrow_meshes = []
        self._arrows_dirty = True

    def _rebuild_arrow_meshes(self) -> None:
        self._clear_arrow_meshes()
        settings = self._arrow_settings
        square_size = float(self._cfg["geometry"]["square_size"])
        for from_square, to_square, color in self._arrows:
            start = square_center_for_square(from_square, square_size, self._flipped)
            end = square_center_for_square(to_square, square_size, self._flipped)
            buffers = build_arrow_mesh(
                start,
                end,
                settings.shaft_width,
                settings.head_length,
                settings.head_width,
                settings.lift,
            )
            if buffers is None:
                continue
            mesh = self._upload_mesh(buffers)
            if mesh is None:
                continue
            self._arrow_meshes.append(
                (mesh, (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0))
            )
        self._arrows_dirty = False

    def _draw_move_arrows(self, view_proj: List[float]) -> None:
        if self._gl is None:
            return
        if self._arrows_dirty:
            self._rebuild_arrow_meshes()
        if not self._arrow_meshes:
            return
        opacity = float(self._arrow_settings.opacity)
        self._draw_board_overlays(view_proj, self._arrow_meshes, opacity)

    def _clear_trajectory_meshes(self) -> None:
        for mesh, _color in self._trajectory_meshes:
            self._destroy_mesh(mesh)
        self._trajectory_meshes = []
        self._trajectories_dirty = True

    def _append_trajectory_mesh(
        self,
        buffers: Optional[MeshBuffers],
        color: Tuple[int, int, int],
    ) -> None:
        if buffers is None:
            return
        mesh = self._upload_mesh(buffers)
        if mesh is None:
            return
        self._trajectory_meshes.append(
            (mesh, (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0))
        )

    def _rebuild_trajectory_meshes(self) -> None:
        self._clear_trajectory_meshes()
        settings = self._trajectory_settings
        square_size = float(self._cfg["geometry"]["square_size"])
        for overlay in self._trajectories:
            centers = [
                square_center_for_square(square, square_size, self._flipped)
                for square in overlay["squares"]
            ]
            segment_count = len(centers) - 1
            for index in range(segment_count):
                fade = trajectory_fade_factor(index)
                color = interpolate_rgb(overlay["color_full"], overlay["color_faded"], fade)
                width_px = overlay["width_end"] + (overlay["width_start"] - overlay["width_end"]) * fade
                width = max(0.0, width_px * settings.line_width_scale)
                polyline = sample_trajectory_segment(
                    centers,
                    index,
                    use_straight=bool(overlay["use_straight"]),
                    curve_factor=float(overlay["curve_factor"]),
                    square_size=square_size,
                    samples=settings.curve_samples,
                )
                self._append_trajectory_mesh(
                    build_ribbon_mesh(polyline, width, settings.lift),
                    color,
                )
                radius = width * 0.5
                self._append_trajectory_mesh(
                    build_disk_mesh(polyline[0], radius, settings.lift, settings.disk_segments)
                    if polyline
                    else None,
                    color,
                )
                self._append_trajectory_mesh(
                    build_disk_mesh(polyline[-1], radius, settings.lift, settings.disk_segments)
                    if polyline
                    else None,
                    color,
                )
            if overlay["markers_enabled"]:
                marker_radius = overlay["marker_size"] * 0.5 * settings.marker_radius_scale
                if overlay["has_start"]:
                    self._append_trajectory_mesh(
                        build_disk_mesh(
                            centers[0],
                            marker_radius,
                            settings.marker_lift,
                            settings.disk_segments,
                        ),
                        overlay["color_full"],
                    )
                numbered_centers = centers[1:] if overlay["has_start"] else centers
                count = len(numbered_centers)
                for index, center in enumerate(numbered_centers):
                    progress = 0.5 if count == 1 else index / float(count - 1)
                    scale = 0.85 * (1.0 - progress) + 0.50 * progress
                    fade = trajectory_fade_factor(index)
                    color = interpolate_rgb(overlay["color_full"], overlay["color_faded"], fade)
                    self._append_trajectory_mesh(
                        build_disk_mesh(
                            center,
                            marker_radius * scale,
                            settings.marker_lift,
                            settings.disk_segments,
                        ),
                        color,
                    )
        self._trajectories_dirty = False

    def _draw_trajectories(self, view_proj: List[float]) -> None:
        if self._gl is None:
            return
        if self._trajectories_dirty:
            self._rebuild_trajectory_meshes()
        if not self._trajectory_meshes:
            return
        self._draw_board_overlays(view_proj, self._trajectory_meshes, 1.0)

    def _draw_board_overlays(
        self,
        view_proj: List[float],
        meshes: List[Tuple[_GpuMesh, Tuple[float, float, float]]],
        opacity: float,
    ) -> None:
        """Draw flat board overlays above the pieces, and hide them under the board."""
        if self._gl is None or not meshes:
            return
        camera_above_board = self._camera is not None and self._camera.eye()[1] > 0.0
        if camera_above_board:
            # Match the 2D board: arrows and paths stay visible over the pieces.
            self._gl.glDisable(_GL_DEPTH_TEST)
            self._gl.glDepthMask(False)
        else:
            self._gl.glEnable(_GL_DEPTH_TEST)
            self._gl.glDepthMask(True)
        self._gl.glEnable(_GL_CULL_FACE)
        self._gl.glEnable(_GL_BLEND)
        self._gl.glBlendFunc(_GL_SRC_ALPHA, _GL_ONE_MINUS_SRC_ALPHA)
        for mesh, color in meshes:
            self._draw_mesh(
                mesh,
                view_proj,
                _identity(),
                color,
                None,
                None,
                0.0,
                0.0,
                unlit=True,
                opacity=opacity,
            )
        self._gl.glDisable(_GL_BLEND)
        self._gl.glDisable(_GL_CULL_FACE)
        self._gl.glDepthMask(True)
        self._gl.glEnable(_GL_DEPTH_TEST)

    def _draw_piece_shadows(
        self,
        view_proj: List[float],
        square_size: float,
        scale: float,
    ) -> None:
        """Project each piece onto the board along the key light."""
        if self._gl is None or self._program is None:
            return
        shadows = self._shadows
        if not shadows.enabled:
            return
        light_dir = self._cfg["light"]["direction"]
        shadow_matrix = planar_shadow_matrix(light_dir, shadows.lift)
        if shadow_matrix is None:
            return
        if shadows.opacity <= 0.0:
            return

        if not self._ensure_shadow_fbo() or self._shadow_receiver is None or self._shadow_fbo is None:
            return

        mask_width = self._shadow_fbo.width()
        mask_height = self._shadow_fbo.height()
        self._shadow_fbo.bind()
        self._gl.glViewport(0, 0, mask_width, mask_height)
        self._gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        self._gl.glClear(_GL_COLOR_BUFFER_BIT)
        self._gl.glDisable(_GL_DEPTH_TEST)
        self._gl.glDisable(_GL_BLEND)
        self._gl.glDepthMask(False)

        for piece, (cx, cy, cz) in self._drawn_pieces(square_size):
            mesh = self._piece_meshes.get(piece_model_filename(piece))
            if mesh is None:
                continue
            self._draw_mesh(
                mesh,
                view_proj,
                multiply_matrices(shadow_matrix, self._piece_model(piece, cx, cy, cz, scale)),
                (1.0, 1.0, 1.0),
                None,
                None,
                0.0,
                0.0,
                unlit=True,
                opacity=1.0,
            )

        # makeCurrent() rebinds this widget's framebuffer after the shadow mask.
        self.makeCurrent()
        widget_width, widget_height = self._framebuffer_size()
        self._gl.glViewport(0, 0, widget_width, widget_height)
        bg = rgb_from_config(self._cfg["background_color"], self._cfg["background_color"])
        self._gl.glClearColor(bg[0], bg[1], bg[2], 1.0)
        self._gl.glEnable(_GL_BLEND)
        self._gl.glBlendFunc(_GL_SRC_ALPHA, _GL_ONE_MINUS_SRC_ALPHA)
        self._gl.glEnable(_GL_CULL_FACE)
        self._draw_shadow_mask(view_proj, shadows.color, shadows.opacity)
        self._gl.glDisable(_GL_CULL_FACE)
        self._gl.glDisable(_GL_BLEND)
        self._gl.glDepthMask(True)
        self._gl.glEnable(_GL_DEPTH_TEST)
        self._bind_fallback_textures()

    def _framebuffer_size(self) -> Tuple[int, int]:
        dpr = float(self.devicePixelRatio())
        return max(1, int(round(self.width() * dpr))), max(1, int(round(self.height() * dpr)))

    def _ensure_shadow_fbo(self) -> bool:
        width, height = self._framebuffer_size()
        if (
            self._shadow_fbo is not None
            and self._shadow_fbo.isValid()
            and self._shadow_fbo.width() == width
            and self._shadow_fbo.height() == height
        ):
            return True
        self._shadow_fbo = QOpenGLFramebufferObject(width, height)
        if not self._shadow_fbo.isValid():
            self._log("3D board: failed to create shadow mask")
            self._shadow_fbo = None
            return False
        return True

    def _rebuild_shadow_receiver(self) -> None:
        geometry = self._cfg["geometry"]
        frame_cfg = self._cfg["frame"]
        mesh = build_board_top_mesh(
            float(geometry["square_size"]),
            float(frame_cfg["width"]),
            self._shadows.lift,
        )
        self._shadow_receiver = self._upload_mesh(mesh)

    def _draw_shadow_mask(
        self,
        view_proj: List[float],
        color: Tuple[float, float, float],
        opacity: float,
    ) -> None:
        if (
            self._program is None
            or self._gl is None
            or self._shadow_receiver is None
            or self._shadow_fbo is None
        ):
            return
        identity = _identity()
        self._program.setUniformValue("u_mvp", _qt_matrix(view_proj))
        self._program.setUniformValue("u_model", _qt_matrix(identity))
        self._program.setUniformValue("u_color", float(color[0]), float(color[1]), float(color[2]))
        self._program.setUniformValue("u_specular", 0.0)
        self._program.setUniformValue("u_rim", 0.0)
        self._program.setUniformValue("u_use_tex", 1)
        self._program.setUniformValue("u_use_norm", 0)
        self._program.setUniformValue("u_use_alpha", 1)
        self._program.setUniformValue("u_unlit", 1)
        self._program.setUniformValue("u_screen_uv", 1)
        widget_width, widget_height = self._framebuffer_size()
        self._program.setUniformValue("u_viewport", float(widget_width), float(widget_height))
        self._program.setUniformValue("u_alpha_cutoff", 0.1)
        self._program.setUniformValue("u_opacity", float(opacity))
        self._gl.glActiveTexture(_GL_TEXTURE0)
        self._gl.glBindTexture(_GL_TEXTURE_2D, int(self._shadow_fbo.texture()))
        self._program.setUniformValue("u_tex", 0)
        if self._fallback_normal_texture is not None:
            self._gl.glActiveTexture(_GL_TEXTURE1)
            self._fallback_normal_texture.bind()
            self._program.setUniformValue("u_norm", 1)
        self._draw_bound_mesh(self._shadow_receiver)

    def _restore_scene_gl_state(self) -> None:
        if self._gl is None:
            return
        self._gl.glEnable(_GL_DEPTH_TEST)
        self._gl.glDepthFunc(_GL_LEQUAL)

    def _bind_fallback_textures(self) -> None:
        """Keep both shader samplers complete, including after a mesh draw."""
        if self._gl is None:
            return
        if self._fallback_color_texture is not None:
            self._gl.glActiveTexture(_GL_TEXTURE0)
            self._fallback_color_texture.bind()
        if self._fallback_normal_texture is not None:
            self._gl.glActiveTexture(_GL_TEXTURE1)
            self._fallback_normal_texture.bind()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_mouse = event.position().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._last_mouse is not None and event.buttons() & Qt.MouseButton.LeftButton and self._camera:
            pos = event.position().toPoint()
            dx = float(pos.x() - self._last_mouse.x())
            dy = float(pos.y() - self._last_mouse.y())
            self._camera.rotate(dx, dy)
            self._last_mouse = pos
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._last_mouse = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta:
            steps = 1.0 if delta > 0 else -1.0
            self.zoom_steps(steps, wheel=True)
        event.accept()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        mapped = QContextMenuEvent(event.reason(), parent.mapFromGlobal(event.globalPos()), event.globalPos())
        QApplication.sendEvent(parent, mapped)

    def _rebuild_static_meshes(self) -> None:
        self._destroy_mesh(self._square_mesh)
        self._destroy_mesh(self._frame_mesh)
        self._destroy_mesh(self._coordinate_mesh)
        self._destroy_mesh(self._shadow_receiver)
        self._clear_arrow_meshes()
        self._clear_trajectory_meshes()
        self._square_mesh = None
        self._frame_mesh = None
        self._coordinate_mesh = None
        self._shadow_receiver = None
        geometry = self._cfg["geometry"]
        frame_cfg = self._cfg["frame"]
        square_size = float(geometry["square_size"])
        thickness = float(geometry["square_thickness"])
        frame_width = float(frame_cfg["width"])
        frame_thickness = float(frame_cfg["thickness"])
        self._square_mesh = self._upload_mesh(build_square_mesh(square_size, thickness))
        self._frame_mesh = self._upload_mesh(build_frame_mesh(square_size, frame_thickness, frame_width))
        self._rebuild_shadow_receiver()
        self._rebuild_coordinate_atlas()
        self._rebuild_coordinate_mesh()

    def _rebuild_coordinate_atlas(self) -> None:
        coords = self._cfg["coordinates"]
        cell = max(1, int(coords["atlas_pixel_size"]))
        image = QImage(
            cell * len(_COORDINATE_GLYPHS),
            cell,
            QImage.Format.Format_RGBA8888,
        )
        image.fill(QColor(0, 0, 0, 0))
        board = (
            self.config.get("ui", {})
            .get("panels", {})
            .get("main", {})
            .get("board", {})
            .get("coordinates", {})
        )
        font = QFont(str(board.get("font_family", "Sans Serif")))
        font.setPixelSize(max(1, int(coords["font_pixel_size"])))
        style = str(board.get("font_style", "normal"))
        font.setBold(style == "bold")
        font.setItalic(style == "italic")
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255))
        for index, glyph in enumerate(_COORDINATE_GLYPHS):
            painter.drawText(
                index * cell,
                0,
                cell,
                cell,
                int(Qt.AlignmentFlag.AlignCenter),
                glyph,
            )
        painter.end()
        self._destroy_texture(self._coordinate_texture)
        self._coordinate_texture = QOpenGLTexture(
            image, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps
        )
        self._coordinate_texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        self._coordinate_texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        self._coordinate_texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)

    def _rebuild_coordinate_mesh(self) -> None:
        self._destroy_mesh(self._coordinate_mesh)
        self._coordinate_mesh = None
        geometry = self._cfg["geometry"]
        frame_cfg = self._cfg["frame"]
        coords = self._cfg["coordinates"]
        labels = coordinate_labels(
            float(geometry["square_size"]),
            float(frame_cfg["width"]),
            float(coords["lift"]),
            self._flipped,
        )
        mesh, uvs = build_coordinate_mesh(labels, float(coords["size"]))
        self._coordinate_mesh = self._upload_mesh(mesh, uvs)

    def _load_piece_meshes(self) -> None:
        for mesh in self._piece_meshes.values():
            self._destroy_mesh(mesh)
        self._piece_meshes = {}
        pieces_cfg = self._cfg["pieces"]
        rel = str(pieces_cfg["path"])
        folder = get_app_resource_path(rel)
        white = rgb_from_config(pieces_cfg["white_color"], pieces_cfg["white_color"])
        black = rgb_from_config(pieces_cfg["black_color"], pieces_cfg["black_color"])
        names = [
            f"{kind}_{color}.glb"
            for kind in ("pawn", "knight", "bishop", "rook", "queen", "king")
            for color in ("white", "black")
        ]
        for name in names:
            path = folder / name
            fallback = white if name.endswith("_white.glb") else black
            try:
                mesh = load_glb_mesh(path, fallback_color=fallback)
            except Exception as exc:
                self._log(f"3D board: failed to load {path}: {exc}")
                continue
            gpu = self._upload_glb(mesh)
            if gpu is not None:
                self._piece_meshes[name] = gpu

    def _upload_glb(self, mesh: GlbMesh) -> Optional[_GpuMesh]:
        buffers = MeshBuffers(mesh.positions, mesh.normals, mesh.indices)
        gpu = self._upload_mesh(buffers, mesh.uvs, mesh.tangents)
        if gpu is None:
            return None
        if mesh.albedo_png:
            gpu.texture = self._texture_from_png(mesh.albedo_png)
        if mesh.normal_png:
            gpu.normal_texture = self._texture_from_png(mesh.normal_png)
        return gpu

    def _upload_mesh(
        self,
        mesh: MeshBuffers,
        uvs: Optional[Tuple[float, ...]] = None,
        tangents: Optional[Tuple[float, ...]] = None,
    ) -> Optional[_GpuMesh]:
        vertex_count = len(mesh.positions) // 3
        uv_values = uvs if uvs is not None and len(uvs) >= vertex_count * 2 else (0.0,) * (vertex_count * 2)
        tan_values = (
            tangents
            if tangents is not None and len(tangents) >= vertex_count * 4
            else (1.0, 0.0, 0.0, 1.0) * vertex_count
        )
        interleaved: List[float] = []
        for i in range(vertex_count):
            interleaved.extend(mesh.positions[i * 3 : i * 3 + 3])
            interleaved.extend(mesh.normals[i * 3 : i * 3 + 3])
            interleaved.extend(uv_values[i * 2 : i * 2 + 2])
            interleaved.extend(tan_values[i * 4 : i * 4 + 4])
        vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        ibo = QOpenGLBuffer(QOpenGLBuffer.Type.IndexBuffer)
        if not vbo.create() or not ibo.create():
            return None
        vbo.bind()
        vdata = array.array("f", interleaved).tobytes()
        vbo.allocate(vdata, len(vdata))
        vbo.release()
        ibo.bind()
        idata = array.array("I", mesh.indices).tobytes()
        ibo.allocate(idata, len(idata))
        ibo.release()
        return _GpuMesh(vbo=vbo, ibo=ibo, index_count=len(mesh.indices))

    def _texture_from_png(self, png: bytes) -> Optional[QOpenGLTexture]:
        image = QImage.fromData(png)
        if image.isNull():
            return None
        image = image.convertToFormat(QImage.Format.Format_RGBA8888)
        texture = QOpenGLTexture(image, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps)
        texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        return texture

    def _solid_texture(self, color: QColor) -> QOpenGLTexture:
        image = QImage(1, 1, QImage.Format.Format_RGBA8888)
        image.fill(color)
        texture = QOpenGLTexture(image, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps)
        texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        return texture

    def _create_fallback_textures(self) -> None:
        """Keep both shader samplers complete even when a mesh has no texture."""
        self._destroy_texture(self._fallback_color_texture)
        self._destroy_texture(self._fallback_normal_texture)
        self._fallback_color_texture = self._solid_texture(QColor(255, 255, 255, 255))
        # Flat tangent-space normal: +Z, encoded as RGB.
        self._fallback_normal_texture = self._solid_texture(QColor(128, 128, 255, 255))

    def _draw_mesh(
        self,
        mesh: _GpuMesh,
        view_proj: List[float],
        model: List[float],
        color: Tuple[float, float, float],
        texture: Optional[QOpenGLTexture],
        normal_texture: Optional[QOpenGLTexture],
        specular: float,
        rim: float,
        use_alpha: bool = False,
        unlit: bool = False,
        alpha_cutoff: float = 0.0,
        opacity: float = 1.0,
    ) -> None:
        if self._program is None or self._gl is None:
            return
        mvp = multiply_matrices(view_proj, model)
        self._program.setUniformValue("u_mvp", _qt_matrix(mvp))
        self._program.setUniformValue("u_model", _qt_matrix(model))
        self._program.setUniformValue("u_color", float(color[0]), float(color[1]), float(color[2]))
        self._program.setUniformValue("u_specular", float(specular))
        self._program.setUniformValue("u_rim", float(rim))
        use_tex = 1 if texture is not None else 0
        use_norm = 1 if normal_texture is not None else 0
        self._program.setUniformValue("u_use_tex", use_tex)
        self._program.setUniformValue("u_use_norm", use_norm)
        self._program.setUniformValue("u_use_alpha", 1 if use_alpha else 0)
        self._program.setUniformValue("u_unlit", 1 if unlit else 0)
        self._program.setUniformValue("u_alpha_cutoff", float(alpha_cutoff))
        self._program.setUniformValue("u_opacity", float(opacity))
        self._program.setUniformValue("u_screen_uv", 0)
        # Apple's GL driver validates every sampler, even unused ones.
        color_texture = texture if texture is not None else self._fallback_color_texture
        normal_map = normal_texture if normal_texture is not None else self._fallback_normal_texture
        if color_texture is not None:
            self._gl.glActiveTexture(_GL_TEXTURE0)
            color_texture.bind()
            self._program.setUniformValue("u_tex", 0)
        if normal_map is not None:
            self._gl.glActiveTexture(_GL_TEXTURE1)
            normal_map.bind()
            self._program.setUniformValue("u_norm", 1)
        self._draw_bound_mesh(mesh)
        # Leave the samplers bound. Unbinding them while this program can still
        # be validated makes Apple's driver log GLD_TEXTURE_INDEX_2D.

    def _draw_bound_mesh(self, mesh: _GpuMesh) -> None:
        if self._program is None or self._gl is None:
            return
        stride = _VERTEX_STRIDE_FLOATS * 4
        mesh.vbo.bind()
        mesh.ibo.bind()
        self._program.enableAttributeArray(0)
        self._program.enableAttributeArray(1)
        self._program.enableAttributeArray(2)
        self._program.enableAttributeArray(3)
        self._program.setAttributeBuffer(0, _GL_FLOAT, 0, 3, stride)
        self._program.setAttributeBuffer(1, _GL_FLOAT, 12, 3, stride)
        self._program.setAttributeBuffer(2, _GL_FLOAT, 24, 2, stride)
        self._program.setAttributeBuffer(3, _GL_FLOAT, 32, 4, stride)
        self._gl.glDrawElements(_GL_TRIANGLES, mesh.index_count, _GL_UNSIGNED_INT, None)
        self._program.disableAttributeArray(0)
        self._program.disableAttributeArray(1)
        self._program.disableAttributeArray(2)
        self._program.disableAttributeArray(3)
        mesh.ibo.release()
        mesh.vbo.release()

    def _log(self, message: str) -> None:
        try:
            LoggingService.get_instance().debug(message)
        except Exception:
            pass


def _identity() -> List[float]:
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def _qt_matrix(values: List[float]) -> QMatrix4x4:
    return QMatrix4x4(
        values[0], values[4], values[8], values[12],
        values[1], values[5], values[9], values[13],
        values[2], values[6], values[10], values[14],
        values[3], values[7], values[11], values[15],
    )
