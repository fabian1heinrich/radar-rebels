FROM ghcr.io/astral-sh/uv:0.13.10 AS uv
FROM mcr.microsoft.com/devcontainers/python:3-3.13-trixie

COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_LINK_MODE=copy
