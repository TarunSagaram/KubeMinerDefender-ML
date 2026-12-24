# Build from the project folder: docker build -f scorer/Dockerfile .
FROM python:3.13-slim
WORKDIR /app
COPY scorer/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scorer/app.py ml/features.py ./
COPY ml/model model
USER 10001
EXPOSE 5000
CMD ["python", "app.py"]
