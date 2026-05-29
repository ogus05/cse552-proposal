def a(x):
    return x


def b(x):
    return x


def handler(req):
    if req.flag:
        f = a
    else:
        f = b
    y = f(req)
    return y
