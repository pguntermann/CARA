"""OpenGL 3D chessboard view."""

from __future__ import annotations

import array
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import chess
from PyQt6.QtCore import Qt, QPoint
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
    board_3d_config,
    build_coordinate_mesh,
    build_frame_mesh,
    build_square_mesh,
    camera_from_config,
    coordinate_labels,
    interpolate_point,
    iter_board_pieces,
    look_at_matrix,
    multiply_matrices,
    perspective_matrix,
    piece_model_filename,
    piece_yaw_degrees,
    rgb_from_config,
    rotation_y_matrix,
    scale_matrix,
    square_center,
    square_center_for_square,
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
_COORDINATE_GLYPHS = "abcdefgh12345678"
_VERTEX_STRIDE_FLOATS = 12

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
        vec4 tex = texture2D(u_tex, v_uv);
        if (u_use_alpha == 1 && tex.a < u_alpha_cutoff) {
            discard;
        }
        base = tex.rgb;
        alpha = tex.a;
    }
    if (u_unlit == 1) {
        gl_FragColor = vec4(base * u_color, alpha);
        return;
    }
    gl_FragColor = vec4(clamp(base * shade + vec3(spec + rim), 0.0, 1.0), 1.0);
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
        if self._ready:
            self.makeCurrent()
            self._rebuild_coordinate_mesh()
            self.doneCurrent()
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
        view = look_at_matrix(self._camera.eye())
        view_proj = multiply_matrices(proj, view)
        light = self._cfg["light"]
        light_dir = light["direction"]
        fill_dir = light["fill_direction"]
        eye = self._camera.eye()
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
        yaw_white = float(pieces_cfg["knight_yaw_white_degrees"])
        yaw_black = float(pieces_cfg["knight_yaw_black_degrees"])
        face_left = bool(pieces_cfg["knights_face_left"])
        straight_white = float(pieces_cfg["knight_straight_yaw_white_degrees"])
        straight_black = float(pieces_cfg["knight_straight_yaw_black_degrees"])
        white_fallback = rgb_from_config(pieces_cfg["white_color"], pieces_cfg["white_color"])
        black_fallback = rgb_from_config(pieces_cfg["black_color"], pieces_cfg["black_color"])
        hidden_squares = {to_square for _piece, _from_square, to_square in self._animating_pieces}

        def _draw_piece(piece: chess.Piece, cx: float, cy: float, cz: float) -> None:
            mesh = self._piece_meshes.get(piece_model_filename(piece))
            if mesh is None:
                return
            yaw = piece_yaw_degrees(
                piece,
                self._flipped,
                yaw_white,
                yaw_black,
                face_left,
                straight_white,
                straight_black,
            )
            model = multiply_matrices(
                translation_matrix(cx, cy, cz),
                multiply_matrices(rotation_y_matrix(yaw), scale_matrix(scale)),
            )
            color = white_fallback if piece.color == chess.WHITE else black_fallback
            self._draw_mesh(
                mesh,
                view_proj,
                model,
                color,
                mesh.texture,
                mesh.normal_texture,
                self._piece_specular,
                self._piece_rim,
            )

        for piece, file_index, rank in iter_board_pieces(self._board):
            if chess.square(file_index, rank) in hidden_squares:
                continue
            cx, cy, cz = square_center(file_index, rank, square_size, self._flipped)
            _draw_piece(piece, cx, cy, cz)

        if self._animating_pieces:
            progress = self._move_anim_progress
            for piece, from_square, to_square in self._animating_pieces:
                start = square_center_for_square(from_square, square_size, self._flipped)
                end = square_center_for_square(to_square, square_size, self._flipped)
                cx, cy, cz = interpolate_point(start, end, progress)
                _draw_piece(piece, cx, cy, cz)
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
        geometry = self._cfg["geometry"]
        frame_cfg = self._cfg["frame"]
        square_size = float(geometry["square_size"])
        thickness = float(geometry["square_thickness"])
        frame_width = float(frame_cfg["width"])
        frame_thickness = float(frame_cfg["thickness"])
        self._square_mesh = self._upload_mesh(build_square_mesh(square_size, thickness))
        self._frame_mesh = self._upload_mesh(build_frame_mesh(square_size, frame_thickness, frame_width))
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
        if self._coordinate_texture is not None:
            self._coordinate_texture.destroy()
        self._coordinate_texture = QOpenGLTexture(
            image, QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps
        )
        self._coordinate_texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        self._coordinate_texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        self._coordinate_texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)

    def _rebuild_coordinate_mesh(self) -> None:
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
        if self._fallback_color_texture is not None:
            self._fallback_color_texture.destroy()
        if self._fallback_normal_texture is not None:
            self._fallback_normal_texture.destroy()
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
        # Leave the samplers bound. Unbinding them while this program can still
        # be validated makes Apple's driver log GLD_TEXTURE_INDEX_2D.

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
