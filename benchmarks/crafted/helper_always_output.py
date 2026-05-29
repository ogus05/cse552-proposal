def always():
    send_output("done")


def late():
    return open("late.txt")


def handler(req):
    always()
    late()
