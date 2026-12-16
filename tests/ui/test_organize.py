import pymupdf
from PySide6.QtCore import QModelIndex, QPoint, Qt
from PySide6.QtTest import QTest

from revpdf.ui.dialogs.combine import build_combined
from revpdf.ui.dialogs.crop import margin_rects
from revpdf.ui.dialogs.split import write_split
from revpdf.ui.tools.crop_tool import CropTool
from tests.ui.conftest import settle


def _page_texts(doc):
    return [p.get_text().split()[1] for p in doc]


def test_grid_drag_reorders(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    win.set_mode("Organize")
    grid = tab.extras["organize_grid"]
    assert tab.stack.currentWidget() is grid
    model = grid.model()
    data = model.mimeData([model.index(2)])
    model.dropMimeData(data, Qt.DropAction.MoveAction, 0, 0, QModelIndex())
    assert _page_texts(tab.session.doc) == ["2", "0", "1"]
    assert model.rowCount() == 3
    grid.select_pages([0, 1])
    win.organize.rotate(90)
    assert [p.rotation for p in tab.session.doc] == [90, 90, 0]
    win.set_mode("Home")
    assert tab.stack.currentWidget() is tab.view


def test_extract_opens_new_tab(win, qtbot, sample_pdf):
    tab = win.open_path(sample_pdf)
    assert win.organize.extract_pages("2-3", delete_after=True)
    new = win.current_tab()
    assert new is not tab
    assert _page_texts(new.session.doc) == ["1", "2"]
    assert _page_texts(tab.session.doc) == ["0"]


def test_split_every_page(win, qtbot, sample_pdf, tmp_path):
    tab = win.open_path(sample_pdf)
    written = write_split(tab.session.doc, "count", str(tmp_path / "out"), "sample", count=1)
    assert [p.split("\\")[-1].split("/")[-1] for p in written] == ["sample_001.pdf", "sample_002.pdf", "sample_003.pdf"]
    assert all(pymupdf.open(p).page_count == 1 for p in written)


def test_combine_with_bookmarks(sample_pdf):
    data = build_combined([(sample_pdf, ""), (sample_pdf, "")], True)
    d = pymupdf.open(stream=data)
    assert d.page_count == 6
    assert [e[1:] for e in d.get_toc()] == [["sample", 1], ["sample", 4]]
    data = build_combined([(sample_pdf, "2-3")], False)
    assert pymupdf.open(stream=data).page_count == 2


def test_crop_tool_on_rotated_page(win, qtbot, rotated_pdf):
    tab = win.open_path(rotated_pdf)
    v = tab.view
    v.set_zoom(1.0)
    v.goto(0)
    settle(qtbot, v)
    win.set_tool(CropTool(win))
    # display-space rect on the rotated page (display size 792 x 612)
    # the text line runs vertically near display x≈706-724, y≈72-260
    disp = pymupdf.Rect(650, 40, 780, 340)
    page_item = v.items_[0]
    top_left = v.mapFromScene(page_item.mapToScene(disp.x0, disp.y0))
    bottom_right = v.mapFromScene(page_item.mapToScene(disp.x1, disp.y1))
    vp = v.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, top_left)
    QTest.mouseMove(vp, (top_left + bottom_right) / 2)
    QTest.mouseMove(vp, bottom_right)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bottom_right)
    QTest.keyClick(vp, Qt.Key.Key_Return)
    page = tab.session.doc[0]
    assert page.rotation == 90
    assert abs(page.rect.width - 130) <= 1.5 and abs(page.rect.height - 300) <= 1.5
    pix = page.get_pixmap(dpi=72)
    assert abs(pix.width - 130) <= 2 and abs(pix.height - 300) <= 2
    assert "alpha beta gamma" in page.get_text()


def test_crop_margins_rotated(rotated_pdf):
    d = pymupdf.open(rotated_pdf)
    rects = margin_rects(d, [0, 1], 10, 20, 30, 40)
    from revpdf.core.ops import pages

    pages.crop_each(d, rects)
    assert (round(d[0].rect.width), round(d[0].rect.height)) == (792 - 40, 612 - 60)
    assert (round(d[1].rect.width), round(d[1].rect.height)) == (612 - 40, 792 - 60)
    white = margin_rects(d, [2], 0, 0, 0, 0, remove_white=True)
    pages.crop_each(d, white)
    assert d[2].rect.height < 40 and "gamma" in d[2].get_text()
