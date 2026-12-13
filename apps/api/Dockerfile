# Builds both Go binaries; the same image runs the API or the worker.
FROM golang:1.26 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags '-s -w' -o /out/api ./cmd/api && \
    CGO_ENABLED=0 go build -trimpath -ldflags '-s -w' -o /out/worker ./cmd/worker

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends stockfish ca-certificates && \
    rm -rf /var/lib/apt/lists/* && useradd --system --uid 10001 skewer
ENV STOCKFISH_PATH=/usr/games/stockfish
COPY --from=build /out/api /out/worker /usr/local/bin/
USER skewer
EXPOSE 8080
CMD ["api"]
