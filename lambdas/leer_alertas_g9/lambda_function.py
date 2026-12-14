import json, boto3
from decimal import Decimal
from boto3.dynamodb.conditions import Key

T = boto3.resource("dynamodb").Table("Alertas_g9")
H = {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"}


def conv(o):
    return (
        [conv(x) for x in o]
        if isinstance(o, list)
        else (
            {k: conv(v) for k, v in o.items()}
            if isinstance(o, dict)
            else (
                (int(o) if o == o.to_integral_value() else float(o))
                if isinstance(o, Decimal)
                else o
            )
        )
    )


def lambda_handler(event, context):
    r = T.query(
        KeyConditionExpression=Key("sector_id").eq("sector01"),
        ScanIndexForward=False,
        Limit=25,
    )
    return {
        "statusCode": 200,
        "headers": H,
        "body": json.dumps(conv(r.get("Items", []))),
    }
