from mangum import Mangum
from src.main import app

handler = Mangum(app)


def lambda_handler(event, context):
    return handler(event, context)
