# Use an official Python runtime as a parent image
FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
# India time: on UTC, a letter dated today looked like the future before 05:30
ENV TZ=IST-5:30

# Set work directory
WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project files
COPY . .

# Expose the application port (informational — Render injects $PORT at runtime)
EXPOSE 8004

# Run the application — bind to $PORT if the platform sets one (Render does),
# else fall back to native's default 8004.
CMD ["sh", "-c", "uvicorn main_native:app --host 0.0.0.0 --port ${PORT:-8004}"]
