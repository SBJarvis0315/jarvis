from PIL import Image, ImageDraw

from notionwp.logo_tool import cutout, recolor


def test_cutout_removes_white_background_and_crops(tmp_path):
    src = tmp_path / "logo.jpg"
    im = Image.new("RGB", (200, 80), "white")
    ImageDraw.Draw(im).rectangle((50, 20, 150, 60), fill=(236, 111, 36))
    im.save(src)
    out = cutout(src, tmp_path / "out.png")
    res = Image.open(out)
    assert res.mode == "RGBA"
    assert abs(res.width - 101) <= 4 and abs(res.height - 41) <= 4
    assert res.getpixel((res.width // 2, res.height // 2))[3] == 255


def test_recolor_keeps_shape(tmp_path):
    src = tmp_path / "w.png"
    im = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    im.putpixel((5, 5), (255, 255, 255, 255))
    im.save(src)
    res = Image.open(recolor(src, tmp_path / "n.png", "#023E8A"))
    assert res.getpixel((5, 5)) == (2, 62, 138, 255) and res.getpixel((0, 0))[3] == 0
