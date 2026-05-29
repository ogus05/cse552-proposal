def handler(req):
    f = eval(req.name)
    x = f(req)
    return x
