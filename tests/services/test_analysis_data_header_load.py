"""Analysis tags load from PGN headers without a full movetext parse."""

from __future__ import annotations

from app.models.database_model import GameData
from app.models.moveslist_model import MoveData
from app.services.analysis_data_storage_service import AnalysisDataStorageService


_PGN = """[Event "Header load"]
[White "Ada"]
[Black "Ben"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 *
"""


def _game() -> GameData:
    return GameData(
        game_number=1,
        white="Ada",
        black="Ben",
        result="*",
        pgn=_PGN,
    )


def _moves() -> list[MoveData]:
    return [
        MoveData(1, white_move="e4", black_move="e5", fen_white="fen-w1", fen_black="fen-b1"),
        MoveData(2, white_move="Nf3", black_move="Nc6", fen_white="fen-w2", fen_black="fen-b2"),
    ]


def test_load_analysis_data_reads_stored_moves_from_headers() -> None:
    game = _game()
    assert AnalysisDataStorageService.store_analysis_data(game, _moves())
    assert AnalysisDataStorageService.has_analysis_data(game)

    loaded = AnalysisDataStorageService.load_analysis_data(game)
    assert loaded is not None
    assert [move.white_move for move in loaded] == ["e4", "Nf3"]
    assert loaded[0].fen_black == "fen-b1"

    headers = AnalysisDataStorageService._read_headers(game.pgn)
    from_headers = AnalysisDataStorageService.load_analysis_data_from_headers(headers, game)
    assert from_headers is not None
    assert from_headers[1].black_move == "Nc6"
