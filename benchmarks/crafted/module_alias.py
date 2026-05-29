import json as js
from PIL import Image as Img


def handler(req):
    x = js.loads(req.body)
    img = Img.open("input.jpg")
    return x
