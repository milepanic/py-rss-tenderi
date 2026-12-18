FROM python:3.13-alpine
WORKDIR /app
COPY tenderi.py .
RUN adduser -D -H app
USER app
ENV PYTHONUNBUFFERED=1 PORT=8080
EXPOSE 8080
HEALTHCHECK --interval=5m --timeout=10s --start-period=5m \
  CMD wget -qO- http://127.0.0.1:8080/health >/dev/null || exit 1
CMD ["python", "tenderi.py"]
