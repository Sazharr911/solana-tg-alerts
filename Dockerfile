FROM python:3.12-slim
WORKDIR /app
COPY bot.py ./
COPY lib ./lib
ENV PYTHONUNBUFFERED=1
CMD ["python3", "bot.py"]
