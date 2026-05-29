import torch


def handler(req):
    base = "models/"
    name = "resnet.pkl"
    path = base + name
    model = torch.load(path)
    return model
