# Use an official Python runtime as a parent image
FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install system dependencies (libgl1-mesa-glx was renamed to libgl1 in newer
# Debian bases — python:3.11-slim moved to trixie, which dropped the old name)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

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
