def load_model():
    return open("model.pkl")


def preprocess(x):
    return x


def handler(req):
    m = load_model()
    y = preprocess(req)
    return y
