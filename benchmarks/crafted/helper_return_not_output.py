def helper():
    return open("helper.txt")


def late():
    return open("late.txt")


def handler(req):
    x = helper()
    y = late()
    return y
