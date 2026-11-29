# Dated base and snapshot repository pin the build environment, including all apt dependencies.
FROM debian:bullseye-20250224-slim
RUN printf '%s\n' 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/20250224T000000Z bullseye main' > /etc/apt/sources.list \
 && rm -f /etc/apt/sources.list.d/* \
 && dpkg --add-architecture i386 \
 && apt-get -o Acquire::Check-Valid-Until=false update \
 && apt-get install -y --no-install-recommends \
    ca-certificates git python3 gcc g++ gcc-multilib g++-multilib pkg-config binutils patchelf \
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
