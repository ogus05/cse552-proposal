def maybe(flag):
    if flag:
        send_output("done")
    else:
        return 0


def late():
    return open("late.txt")


def handler(req):
    maybe(req.flag)
    x = late()
    return x
