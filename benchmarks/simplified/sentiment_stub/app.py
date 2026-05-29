import pickle


def load_model():
    f = open("data/model.pkl", "rb")
    return pickle.load(f)


def handler(req):
    model = load_model()
    return {"sentiment": "positive"}
