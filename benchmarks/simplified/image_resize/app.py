from PIL import Image


def load_image():
    return Image.open("data/input.jpg.placeholder")


def handler(req):
    img = load_image()
    return {"ok": True}
