def step():
    return open("step.txt")


def handler(req):
    for x in req.items:
        step()
    return "ok"
