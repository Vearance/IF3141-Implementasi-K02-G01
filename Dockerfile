FROM odoo:17@sha256:8779f8157ddcc37b84014c94646073f46fd4ad776b7a5d95fc3b0dc73a24a8fa

USER root
COPY requirements-runtime.txt /tmp/requirements-runtime.txt
RUN /usr/bin/python3 -m pip install --disable-pip-version-check --no-cache-dir \
    --require-hashes --only-binary=:all: --no-deps --target /opt/gumijus/python \
    -r /tmp/requirements-runtime.txt
ENV PYTHONPATH=/opt/gumijus/python
USER odoo
