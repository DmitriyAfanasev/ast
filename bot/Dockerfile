FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY telegram_bot ./telegram_bot
RUN pip install --no-cache-dir . && useradd --create-home bot
USER bot
CMD ["python", "-m", "telegram_bot"]
