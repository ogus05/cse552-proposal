import boto3


def handler(req):
    s3 = boto3.client("s3")
    obj = s3.get_object(Bucket="mybucket", Key="input.txt")
    return obj
