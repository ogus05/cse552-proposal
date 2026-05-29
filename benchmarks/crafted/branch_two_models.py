def small():
    return open("small.pkl")


def large():
    return open("large.pkl")


def handler(req):
    if req.use_large:
        m = large()
    else:
        m = small()
    return m
