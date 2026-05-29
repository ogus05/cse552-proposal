import boto3


def handler(req):
    s3 = boto3.client("s3")
    obj = s3.get_object(Bucket="inputs", Key="request.json")
    s3.put_object(Bucket="outputs", Key="response.json", Body=obj)
    late = open("late.txt")
    return late
