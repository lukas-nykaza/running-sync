# The dashboard on Google Cloud Run (see deploy_gcp.sh). Only the code goes in the image: your runs and
# settings live in a Cloud Storage bucket, mounted at /data.
FROM python:3.12-slim
WORKDIR /app
COPY *.py *.html *.css *.js ./
ENV RUNNING_DATA_DIR=/data PYTHONUNBUFFERED=1
CMD ["python3", "dashboard.py", "--cloud"]
