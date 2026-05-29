def load():
    return open("early.txt")


def cleanup():
    return open("late.txt")


def handler(req):
    x = load()
    send_output(x)
    cleanup()
