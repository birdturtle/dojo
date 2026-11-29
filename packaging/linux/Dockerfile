# Dated base and snapshot repository pin the build environment, including all apt dependencies.
FROM debian:bullseye-20250224-slim@sha256:33b7c2e071c29e618182ec872c471f39d2dde3d8904d95f5b7a61acf3a592e7b
# Include security and updates for both architectures. The base image already contains
# security updates; main alone cannot satisfy their exact-version dependencies.
# Use the following day so the snapshot also contains packages installed during the image build.
RUN printf '%s\n' \
    'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/20250225T000000Z bullseye main' \
    'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/20250225T000000Z bullseye-updates main' \
    'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/20250225T000000Z bullseye-security main' \
    > /etc/apt/sources.list \
 && rm -f /etc/apt/sources.list.d/* \
 && dpkg --add-architecture i386 \
 && apt-get -o Acquire::Check-Valid-Until=false update \
 && apt-get install -y --no-install-recommends \
    ca-certificates git python3 gcc g++ gcc-multilib g++-multilib pkg-config binutils patchelf file \
    libasound2-dev libasound2-dev:i386 libpulse-dev libpulse-dev:i386 \
    libx11-dev libx11-dev:i386 libxext-dev libxext-dev:i386 \
    libxrandr-dev libxrandr-dev:i386 libxcursor-dev libxcursor-dev:i386 \
    libxi-dev libxi-dev:i386 libxfixes-dev libxfixes-dev:i386 \
    libxss-dev libxss-dev:i386 libxkbcommon-dev libxkbcommon-dev:i386 \
    libwayland-dev libwayland-dev:i386 libegl-dev libegl-dev:i386 \
    libudev-dev libudev-dev:i386 libusb-1.0-0-dev libusb-1.0-0-dev:i386 \
    desktop-file-utils squashfs-tools xvfb xauth \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
ENV PYTHONDONTWRITEBYTECODE=1 SOURCE_DATE_EPOCH=0
CMD ["python3", "tools/make_linux_release.py"]
