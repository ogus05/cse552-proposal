import torch


def load_model():
    return torch.load("data/model.pkl")


def preprocess(req):
    return req


def handler(req):
    model = load_model()
    x = preprocess(req)
    return {"result": x}
