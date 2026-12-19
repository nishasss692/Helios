FROM public.ecr.aws/lambda/python:3.11

WORKDIR ${LAMBDA_TASK_ROOT}

RUN pip install --no-cache-dir \
    "numpy>=1.26" \
    "scipy>=1.11" \
    "pandas>=2.1" \
    "skyfield>=1.48" \
    "pydantic>=2.6" \
    "fastapi>=0.110" \
    "sqlalchemy>=2.0" \
    "boto3>=1.34" \
    "mangum>=0.17" \
    "python-dotenv>=1.0"

# Fetch ephemeris de440s.bsp during image build
RUN python -c "from pathlib import Path; from skyfield.api import Loader; Path('data/ephemeris').mkdir(parents=True, exist_ok=True); Loader('data/ephemeris')('de440s.bsp')"

COPY core/ ./core/
COPY server/ ./server/
COPY config/ ./config/
COPY deploy/check_no_2024.py ./deploy/check_no_2024.py

# Package ONLY train and day1 snapshots (never data/snapshots/full or data/raw)
COPY data/snapshots/train/ ./data/snapshots/train/
COPY data/snapshots/day1/ ./data/snapshots/day1/

# Build check: fail immediately if any 2024 data or disallowed snapshot is present
RUN python deploy/check_no_2024.py data/snapshots

CMD ["server.api.main.handler"]
