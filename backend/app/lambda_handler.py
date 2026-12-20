"""AWS Lambda entry points (see infra/template.yaml).

api      the FastAPI app behind the Lambda function URL (the Pages Function forwards /api/* here)
evening  the 6:30 PM IST scan; invoke by hand with {"refresh_universe": true} to re-run the weekly filters now
"""
import logging

from mangum import Mangum

from app.main import app

logging.getLogger().setLevel(logging.INFO)
api = Mangum(app, lifespan="off")


def evening(event, context):
    from app.cloud.candles import get_candle_store
    from app.cloud.store import get_store
    from app.jobs.evening import EveningJob

    result = EveningJob(get_store(), get_candle_store()).run(refresh_universe=bool((event or {}).get("refresh_universe")))
    logging.info("evening scan: %s", result)
    return result
