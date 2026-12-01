FROM sc-base:latest

# Google's Antigravity CLI (agy), a closed-source binary from the official GitHub releases,
# pinned by version and SHA-256 (x86_64 only; the AES-NI CPU flag is required). It runs against
# the Gemini API with an API key (settings.json "modelProvider": "gemini", written per trial).
ARG AGY_VERSION=1.5.21
ARG AGY_SHA256=45c992ac7a08475fe895a4fc7cbb865f62d8454027f2f5174a5902c4621b426b
RUN set -eu; \
    curl -fsSL -o /tmp/agy.tgz \
      "https://github.com/google-antigravity/antigravity-cli/releases/download/${AGY_VERSION}/agy_cli_linux_x64.tar.gz"; \
    echo "${AGY_SHA256}  /tmp/agy.tgz" | sha256sum -c -; \
    tar -xzf /tmp/agy.tgz -C /usr/local/bin antigravity; rm /tmp/agy.tgz; \
    chmod 0755 /usr/local/bin/antigravity; ln -s antigravity /usr/local/bin/agy; \
    agy --version | tee /opt/sc/harness_version; chmod 0600 /opt/sc/harness_version
