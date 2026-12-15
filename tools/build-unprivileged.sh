#!/bin/bash
# Build the PiZero LCD HAT image without root.
#
# The normal path is:
#
#     sudo ./build.sh -c config.pizero-lcdhat
#
# This helper is for build hosts where sudo/root is unavailable.  It uses an
# unprivileged user namespace for chroot/mounts, qemu-aarch64 for the arm64
# userland, and a matching arm64 libfakeroot client talking to the host's
# fakeroot daemon for file ownership.  The resulting image contains the same
# stages/config as the normal build; this script only replaces pi-gen's
# privileged image-assembly bits.
#
# Requirements on the build host:
#   * unprivileged user namespaces (unshare -Ur)
#   * qemu-aarch64-static + binfmt_misc in the new mount namespace
#   * fakeroot (Debian package) and dpkg-query
#   * debootstrap, parted/sfdisk, mtools, dosfstools, e2fsprogs, xz,
#     quilt, rsync, curl, bc, gpg, py3
#   * an arm64 libfakeroot .so matching the host fakeroot version
#   * an arm64 static busybox (fetched from the Debian archive if not set)
#
# Set FAKEROOT_ARM64_LIB to an arm64 libfakeroot-sysv.so.  If it is not set,
# the script tries to fetch the matching Debian libfakeroot arm64 package
# (only works on Debian-style hosts with dpkg-query).
# Set BUSYBOX_ARM64 to an arm64 static busybox; otherwise the script fetches
# busybox-static from the Debian arm64 archive.
#
# Build:
#   FAKEROOT_ARM64_LIB=/path/to/libfakeroot-sysv.so \
#   BUILD_NAMESERVER=192.168.1.1 ./tools/build-unprivileged.sh \
#       -c config.pizero-lcdhat

set -Eeuo pipefail

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG="${LCDHAT_UNPRIV_CONFIG:-${BASE_DIR}/config.pizero-lcdhat}"
while getopts ":c:" flag; do
    case "$flag" in
        c) CONFIG="$(realpath "$OPTARG")" ;;
        *) echo "usage: $0 [-c config]" >&2; exit 2 ;;
    esac
done
shift $((OPTIND - 1))
export LCDHAT_UNPRIV_CONFIG="$CONFIG"

die() { echo "build-unprivileged: $*" >&2; exit 1; }

if [ "${LCDHAT_UNPRIV_INSIDE:-0}" != "1" ]; then
    [ "$(id -u)" != "0" ] || die "run this as a normal user (use ./build.sh for a root build)"
    [ -f "$CONFIG" ] || die "config not found: $CONFIG"
    for tool in unshare fakeroot qemu-aarch64-static debootstrap parted sfdisk \
                mke2fs mkfs.vfat mcopy mdir xz curl xxd rsync quilt arch-test; do
        command -v "$tool" >/dev/null 2>&1 || die "missing build tool: $tool"
    done
    export LCDHAT_UNPRIV_INSIDE=1
    # A PID namespace is needed to mount a fresh procfs (for binfmt_misc and
    # for the target chroot) inside an unprivileged user namespace.
    exec unshare -Urmpf -- "$0" "$@"
fi

cd "$BASE_DIR"

setup_env() {
    # shellcheck disable=SC1090
    setup_env_sourced=1
    . "$CONFIG"

    export BASE_DIR
    export ARCH="${ARCH:-arm64}"
    export RELEASE="${RELEASE:-trixie}"
    export IMG_NAME="${IMG_NAME:-pizero2w-lcdhat}"
    export IMG_DATE="${IMG_DATE:-$(date +%Y-%m-%d)}"
    export GIT_HASH="${GIT_HASH:-$(git -C "$BASE_DIR" rev-parse HEAD 2>/dev/null || echo unknown)}"
    export IMG_FILENAME="${IMG_FILENAME:-${IMG_DATE}-${IMG_NAME}-${GIT_HASH:0:7}}"
    export ARCHIVE_FILENAME="${ARCHIVE_FILENAME:-image_${IMG_DATE}-${IMG_NAME}-${GIT_HASH:0:7}}"
    export WORK_DIR="${WORK_DIR:-${BASE_DIR}/work/${IMG_NAME}-unpriv}"
    export ROOTFS_DIR="${WORK_DIR}/rootfs"
    export STAGE_WORK_DIR="${WORK_DIR}"
    export DEPLOY_DIR="${DEPLOY_DIR:-${BASE_DIR}/deploy}"
    export SCRIPT_DIR="${BASE_DIR}/scripts"
    export LOG_FILE="${LOG_FILE:-${WORK_DIR}/build.log}"
    export TARGET_HOSTNAME="${TARGET_HOSTNAME:-pizero-lcdhat}"
    export LOCALE_DEFAULT="${LOCALE_DEFAULT:-en_US.UTF-8}"
    export KEYBOARD_KEYMAP="${KEYBOARD_KEYMAP:-us}"
    export KEYBOARD_LAYOUT="${KEYBOARD_LAYOUT:-English (US)}"
    export TIMEZONE_DEFAULT="${TIMEZONE_DEFAULT:-Asia/Kuala_Lumpur}"
    export WPA_COUNTRY="${WPA_COUNTRY:-}"
    export FIRST_USER_NAME="${FIRST_USER_NAME:-pi}"
    export FIRST_USER_PASS="${FIRST_USER_PASS:-}"
    export DISABLE_FIRST_BOOT_USER_RENAME="${DISABLE_FIRST_BOOT_USER_RENAME:-0}"
    export PASSWORDLESS_SUDO="${PASSWORDLESS_SUDO:-0}"
    export ENABLE_SSH="${ENABLE_SSH:-0}"
    export PUBKEY_ONLY_SSH="${PUBKEY_ONLY_SSH:-0}"
    export PUBKEY_SSH_FIRST_USER="${PUBKEY_SSH_FIRST_USER:-}"
    export ENABLE_CLOUD_INIT="${ENABLE_CLOUD_INIT:-1}"
    export BUILD_NAMESERVER="${BUILD_NAMESERVER:-1.1.1.1}"
    export APT_PROXY="${APT_PROXY:-}"
    export TEMP_REPO="${TEMP_REPO:-}"
    export CLEAN="${CLEAN:-}"
    export USE_QEMU="${USE_QEMU:-0}"
    export STAGE_LIST="${STAGE_LIST:-stage0 stage1 stage2}"
    export DEPLOY_COMPRESSION="${DEPLOY_COMPRESSION:-xz}"
    export COMPRESSION_LEVEL="${COMPRESSION_LEVEL:-6}"
    export IMG_SUFFIX="${IMG_SUFFIX:-}"
    export STAGE="${STAGE:-}"
    export STAGE_DIR="${STAGE_DIR:-}"
    export SUB_STAGE_DIR="${SUB_STAGE_DIR:-}"

    export FAKEROOT_STATE="${WORK_DIR}/fakeroot.state"
    export STEP_DIR="${WORK_DIR}/steps"
    export PATCH_STATE_DIR="${WORK_DIR}/patch-state"
    export BOOT_TREE="${WORK_DIR}/boot-tree"
    export IMG_WORK="${WORK_DIR}/image"
    export LCDHAT_BUILD_LIB="/opt/lcdhat-build/libfakeroot-sysv.so"
    export LCDHAT_BUILD_LIB_HOST="${FAKEROOT_ARM64_LIB:-}"
    export LCDHAT_TARGET_BUSYBOX="/opt/lcdhat-build/busybox"
}

log() {
    printf '[%s] %s\n' "$(date +%T)" "$*"
}

# The normal pi-gen chroot wrapper is replaced by one that works inside a
# user namespace and runs the arm64 userland with the fakeroot client library.
on_chroot() {
    local target="${ROOTFS_DIR:?}"
    [ -x "$target${LCDHAT_TARGET_BUSYBOX}" ] || {
        echo "on_chroot: $target${LCDHAT_TARGET_BUSYBOX} is missing" >&2
        return 1
    }
    env -u LD_PRELOAD chroot "$target" \
        "${LCDHAT_TARGET_BUSYBOX}" env \
        LD_PRELOAD="${LCDHAT_BUILD_LIB}" \
        FAKEROOTDONTTRYCHOWN=1 \
        DEBIAN_FRONTEND=noninteractive \
        LC_ALL=C.UTF-8 \
        HOME=/root \
        PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
        /bin/bash -e
}

run_sub_stage() {
    local sub="$1"
    [ -d "$sub" ] || die "sub-stage directory missing: $sub"
    [ ! -f "$sub/SKIP" ] || { log "skip $(basename "$sub")"; return 0; }
    pushd "$sub" >/dev/null
    local i
    for i in {00..99}; do
        if [ -f "${i}-debconf" ]; then
            log "debconf ${i}"
            on_chroot <<EOF
debconf-set-selections <<SELEOF
$(cat "${i}-debconf")
SELEOF
EOF
        fi
        if [ -f "${i}-packages-nr" ]; then
            local PACKAGES
            PACKAGES="$(sed -f "${SCRIPT_DIR}/remove-comments.sed" < "${i}-packages-nr")"
            if [ -n "$PACKAGES" ]; then
                log "packages-nr ${i}"
                on_chroot <<EOF
apt-get -o Acquire::Retries=3 install --no-install-recommends -y $PACKAGES
EOF
            fi
        fi
        if [ -f "${i}-packages" ]; then
            local PACKAGES
            PACKAGES="$(sed -f "${SCRIPT_DIR}/remove-comments.sed" < "${i}-packages")"
            if [ -n "$PACKAGES" ]; then
                log "packages ${i}"
                on_chroot <<EOF
apt-get -o Acquire::Retries=3 install -y $PACKAGES
EOF
            fi
        fi
        if [ -d "${i}-patches" ]; then
            log "patches ${i}"
            local patch_state="${PATCH_STATE_DIR}/$(basename "$STAGE_DIR")-$(basename "$sub")-${i}"
            mkdir -p "$patch_state"
            pushd "$WORK_DIR" >/dev/null
            ln -snf "$patch_state" .pc
            QUILT_PATCHES="$sub/${i}-patches" \
            QUILT_NO_DIFF_INDEX=1 QUILT_NO_DIFF_TIMESTAMPS=1 QUILT_REFRESH_ARGS='-p ab' \
                quilt upgrade >/dev/null 2>&1 || true
            local rc=0
            QUILT_PATCHES="$sub/${i}-patches" \
            QUILT_NO_DIFF_INDEX=1 QUILT_NO_DIFF_TIMESTAMPS=1 QUILT_REFRESH_ARGS='-p ab' \
                quilt push -a || rc=$?
            case "$rc" in
                0|2) ;;
                *) die "quilt failed for $sub/${i}-patches (rc=$rc)" ;;
            esac
            popd >/dev/null
        fi
        if [ -x "${i}-run.sh" ]; then
            log "run ${i}"
            "./${i}-run.sh"
        elif [ -f "${i}-run.sh" ]; then
            log "skip non-executable ${i}-run.sh"
        fi
        if [ -f "${i}-run-chroot.sh" ]; then
            log "run-chroot ${i}"
            on_chroot < "${i}-run-chroot.sh"
        fi
    done
    popd >/dev/null
}

run_export_subdir() {
    local sub="$1"
    [ -d "$sub" ] || die "export subdirectory missing: $sub"
    [ ! -f "$sub/SKIP" ] || { log "skip $(basename "$sub")"; return 0; }
    pushd "$sub" >/dev/null
    local script
    for script in ${sub}/*-run.sh; do
        [ -f "$script" ] || continue
        if [ -x "$script" ]; then
            log "export $(basename "$sub")/$(basename "$script")"
            "$script"
        else
            log "export (bash) $(basename "$sub")/$(basename "$script")"
            bash "$script"
        fi
    done
    popd >/dev/null
}

step_bootstrap() {
    setup_env
    log "debootstrap first stage (arm64)"
    rm -rf "$ROOTFS_DIR"
    mkdir -p "$ROOTFS_DIR"
    # busybox-static is only needed to start chroot commands with the arm64
    # fakeroot preload; it is purged again before the image is sealed.
    debootstrap \
        --arch=arm64 \
        --components "main,contrib,non-free" \
        --include gnupg \
        --include ca-certificates \
        --exclude=info,ifupdown \
        --foreign \
        "$RELEASE" "$ROOTFS_DIR" http://deb.debian.org/debian/
}

step_debootstrap2() {
    setup_env
    log "debootstrap second stage (qemu + fakeroot)"
    on_chroot <<'EOF'
exec /debootstrap/debootstrap --second-stage
EOF
    rm -rf "$ROOTFS_DIR/debootstrap"
}

step_substage() {
    setup_env
    STAGE_DIR="${LCDHAT_STEP_STAGE_DIR:?}"
    SUB_STAGE_DIR="${LCDHAT_STEP_SUB_STAGE_DIR:?}"
    export STAGE_DIR SUB_STAGE_DIR
    STAGE="$(basename "$STAGE_DIR")"
    export STAGE
    log "===== $STAGE/$(basename "$SUB_STAGE_DIR") ====="
    run_sub_stage "$SUB_STAGE_DIR"
}

step_finalize() {
    setup_env
    log "===== export-image finalisation ====="
    # These are the non-image parts of pi-gen's export-image stage.  The
    # partition/PARTUUID and compression steps are done by step_image below.
    for sub in \
        "$BASE_DIR/export-image/00-allow-rerun" \
        "$BASE_DIR/export-image/01-user-rename" \
        "$BASE_DIR/export-image/02-no-login" \
        "$BASE_DIR/export-image/02-set-sources" \
        "$BASE_DIR/export-image/03-network"; do
        case "$(basename "$sub")" in
            02-set-sources)
                [ "${LCDHAT_EXPORT_UPGRADE:-0}" = "1" ] || {
                    log "skip export-image/02-set-sources (LCDHAT_EXPORT_UPGRADE!=1)"
                    continue
                }
                ;;
        esac
        run_export_subdir "$sub"
    done

    # Remove build-only shims before the last chroot command can no longer run.
    rm -rf "$ROOTFS_DIR/debootstrap"

    # Standard pi-gen finalisation cleanup.
    rm -f "$ROOTFS_DIR/etc/ld.so.preload.disabled"
    rm -f "$ROOTFS_DIR/etc/ld.so.preload"
    rm -f "$ROOTFS_DIR"/etc/passwd- "$ROOTFS_DIR"/etc/group- \
          "$ROOTFS_DIR"/etc/shadow- "$ROOTFS_DIR"/etc/gshadow- \
          "$ROOTFS_DIR"/etc/subuid- "$ROOTFS_DIR"/etc/subgid-
    rm -f "$ROOTFS_DIR"/var/cache/debconf/*-old
    rm -f "$ROOTFS_DIR"/var/lib/dpkg/*-old
    rm -rf "$ROOTFS_DIR"/var/cache/apt/archives/*.deb
    rm -rf "$ROOTFS_DIR"/var/lib/apt/lists/*
    rm -rf "$ROOTFS_DIR"/tmp/* "$ROOTFS_DIR"/var/tmp/* "$ROOTFS_DIR"/run/*
    find "$ROOTFS_DIR/var/log" -type f -exec cp /dev/null {} \; 2>/dev/null || true
    rm -f "$ROOTFS_DIR/etc/ld.so.preload.disabled"
    rm -f "$ROOTFS_DIR/var/lib/dbus/machine-id"
    printf '%s\n' 'uninitialized' > "$ROOTFS_DIR/etc/machine-id"
    rm -f "$ROOTFS_DIR/etc/ssh"/ssh_host_*_key

    # The package lists are already current from stage0/stage2.  If the
    # optional dist-upgrade was not requested, apt lists were just cleaned.
    cat > "$ROOTFS_DIR/etc/initramfs-tools/update-initramfs.conf" <<'EOF'
update_initramfs=yes
EOF
    # MODULES=dep probes /sys for the root device's modules.  This build runs
    # in an unprivileged user namespace where sysfs cannot be mounted (the
    # kernel rejects it as "too revealing").  Generate this image's initramfs
    # with MODULES=most, then leave the stock MODULES=dep setting in place for
    # future kernel updates on the real device, where /sys is mounted.
    if [ -f "$ROOTFS_DIR/etc/initramfs-tools/initramfs.conf" ]; then
        sed -i 's/^MODULES=.*/MODULES=most/' "$ROOTFS_DIR/etc/initramfs-tools/initramfs.conf"
    fi

    # Last chroot command.  The injected busybox and arm64 fakeroot client are
    # removed after this returns.
    on_chroot <<'EOF'
set -e
for k in /lib/modules/*; do
    [ -d "$k" ] && depmod -a "$(basename "$k")"
done
update-initramfs -k all -c
EOF
    if [ -f "$ROOTFS_DIR/etc/initramfs-tools/initramfs.conf" ]; then
        sed -i 's/^MODULES=.*/MODULES=dep/' "$ROOTFS_DIR/etc/initramfs-tools/initramfs.conf"
    fi

    # Remove the build-only files that are not tracked by dpkg.
    rm -f "$ROOTFS_DIR/usr/sbin/policy-rc.d"
    rm -f "$ROOTFS_DIR/etc/apt/apt.conf.d/99-lcdhat-build"
    rm -rf "$ROOTFS_DIR/opt/lcdhat-build"

    # A last sanity check: the bootloader needs these.
    [ -s "$ROOTFS_DIR/boot/firmware/kernel8.img" ] || die "kernel8.img missing from /boot/firmware"
    [ -d "$ROOTFS_DIR/boot/firmware/overlays" ] || die "device-tree overlays missing"
    log "finalisation complete"
}

step_image() {
    setup_env
    log "===== building the flashable image ====="
    [ -d "$BOOT_TREE" ] || die "boot tree missing: $BOOT_TREE"
    [ -f "$BOOT_TREE/cmdline.txt" ] || die "boot tree has no cmdline.txt"
    [ -f "$ROOTFS_DIR/etc/fstab" ] || die "rootfs has no /etc/fstab"

    mkdir -p "$IMG_WORK" "$DEPLOY_DIR"
    local boot_size=$((512 * 1024 * 1024))
    local boot_start=$((8 * 1024 * 1024))
    local root_start=$((boot_start + boot_size))
    local root_bytes
    # du's default unit is 1 KiB blocks; the size arithmetic below is in bytes.
    root_bytes="$(du -x --apparent-size --block-size=1 -s "$ROOTFS_DIR" | cut -f1)"
    local root_size=$((root_bytes * 12 / 10 + 256 * 1024 * 1024))
    root_size=$((((root_size + 8 * 1024 * 1024 - 1) / (8 * 1024 * 1024)) * 8 * 1024 * 1024))
    local img_size=$((root_start + root_size))
    local img_file="${IMG_WORK}/${IMG_FILENAME}.img"
    local root_fs="${IMG_WORK}/root.ext4"
    local boot_fs="${IMG_WORK}/boot.fat"

    rm -f "$img_file" "$root_fs" "$boot_fs"
    truncate -s "$img_size" "$img_file"
    parted --script "$img_file" mklabel msdos
    parted --script "$img_file" unit B mkpart primary fat32 "$boot_start" "$((root_start - 1))"
    parted --script "$img_file" unit B mkpart primary ext4 "$root_start" "$((img_size - 1))"
    local diskid
    diskid="$(sfdisk --disk-id "$img_file" | sed -E 's/^0x//')"
    [ -n "$diskid" ] || die "could not read the MBR disk id"
    local boot_partuuid="${diskid}-01"
    local root_partuuid="${diskid}-02"
    log "partition table: id=$diskid boot=$((boot_size / 1024 / 1024))MiB root=$((root_size / 1024 / 1024))MiB"

    # Point the kernel and fstab at the partition table we just created.
    sed -i -E "s#root=(ROOTDEV|PARTUUID=[0-9A-Fa-f-]+)#root=PARTUUID=${root_partuuid}#" \
        "$BOOT_TREE/cmdline.txt"
    sed -i -E "s#^[^[:space:]]+([[:space:]]+/boot/firmware[[:space:]])#PARTUUID=${boot_partuuid}\\1#" \
        "$ROOTFS_DIR/etc/fstab"
    sed -i -E "s#^[^[:space:]]+([[:space:]]+/[[:space:]])#PARTUUID=${root_partuuid}\\1#" \
        "$ROOTFS_DIR/etc/fstab"
    grep -q "root=PARTUUID=${root_partuuid}" "$BOOT_TREE/cmdline.txt" \
        || die "failed to insert root PARTUUID into cmdline.txt"

    # The root filesystem gets an empty /boot/firmware mountpoint; the files
    # themselves live on the FAT partition.
    truncate -s "$root_size" "$root_fs"
    mke2fs -q -t ext4 -L rootfs -O "^64bit,^huge_file" -d "$ROOTFS_DIR" -F "$root_fs"

    truncate -s "$boot_size" "$boot_fs"
    mkfs.vfat -F 32 -n bootfs -s 1 "$boot_fs" >/dev/null
    (
        cd "$BOOT_TREE"
        while IFS= read -r -d '' entry; do
            mcopy -s -i "$boot_fs" "$entry" ::/ || exit 1
        done < <(find . -mindepth 1 -maxdepth 1 -print0)
    )

    # Fresh filesystems; verify before writing them into the final image.
    e2fsck -fn "$root_fs" >/dev/null 2>&1 || die "root filesystem failed e2fsck"
    fsck.vfat -n "$boot_fs" >/dev/null 2>&1 || die "boot filesystem failed fsck.vfat"

    dd if="$boot_fs" of="$img_file" bs=1M seek=$((boot_start / 1024 / 1024)) \
        conv=notrunc status=none
    dd if="$root_fs" of="$img_file" bs=1M seek=$((root_start / 1024 / 1024)) \
        conv=notrunc status=none

    local archive="${DEPLOY_DIR}/${ARCHIVE_FILENAME}.img.xz"
    rm -f "$archive"
    xz -T0 "-${COMPRESSION_LEVEL}" -c "$img_file" > "$archive"

    {
        printf 'Image: %s\n' "$(basename "$archive")"
        printf 'Build date: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'IMG_NAME: %s\n' "$IMG_NAME"
        printf 'Hostname: %s\n' "$TARGET_HOSTNAME"
        if [ -f "$BOOT_TREE/kernel8.img" ]; then
            printf 'Kernel: kernel8.img (Pi Zero 2 W v8)\n'
        else
            printf 'Kernel: %s\n' "$(basename "$(ls -1 "$BOOT_TREE"/kernel*.img 2>/dev/null | head -1)")"
        fi
        printf 'Source commit: %s\n' "$GIT_HASH"
        printf 'sdcard-image-size: %s bytes\n' "$img_size"
        printf 'PARTUUID boot: %s\n' "$boot_partuuid"
        printf 'PARTUUID root: %s\n' "$root_partuuid"
    } > "${DEPLOY_DIR}/${ARCHIVE_FILENAME}.info"
    sha256sum "$archive" > "${DEPLOY_DIR}/${ARCHIVE_FILENAME}.sha256"
    log "image written: $archive"
}

setup_env

if [ -n "${LCDHAT_STEP:-}" ]; then
    export -f on_chroot log
    case "$LCDHAT_STEP" in
        bootstrap) step_bootstrap ;;
        debootstrap2) step_debootstrap2 ;;
        finalize) step_finalize ;;
        image) step_image ;;
        sub-*) step_substage ;;
        *) die "unknown step: $LCDHAT_STEP" ;;
    esac
    exit 0
fi

mkdir -p "$WORK_DIR" "$STEP_DIR" "$PATCH_STATE_DIR" "$DEPLOY_DIR"
exec > >(tee -a "$LOG_FILE") 2>&1
log "PiZero LCD HAT unprivileged build"
log "config: $CONFIG"
log "work: $WORK_DIR"
log "date/hash: $IMG_DATE / $GIT_HASH"

# One private binfmt_misc instance, so the host's registrations are untouched.
BINFMT_PROC="${WORK_DIR}/.binfmt-proc"
mkdir -p "$BINFMT_PROC"
mount -t proc proc "$BINFMT_PROC"
mount -t binfmt_misc binfmt_misc "$BINFMT_PROC/sys/fs/binfmt_misc"
if [ ! -e "$BINFMT_PROC/sys/fs/binfmt_misc/qemu-aarch64" ]; then
    echo ':qemu-aarch64:M::\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00:\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:/usr/bin/qemu-aarch64-static:OCF' \
        > "$BINFMT_PROC/sys/fs/binfmt_misc/register"
fi

MOUNTS=()
cleanup() {
    trap - EXIT INT TERM
    local m
    for m in "${MOUNTS[@]}"; do
        if mountpoint -q "$m" 2>/dev/null; then
            umount "$m" 2>/dev/null || umount -l "$m" 2>/dev/null || true
        fi
    done
    if mountpoint -q "$BINFMT_PROC/sys/fs/binfmt_misc" 2>/dev/null; then
        umount "$BINFMT_PROC/sys/fs/binfmt_misc" 2>/dev/null || true
    fi
    if mountpoint -q "$BINFMT_PROC" 2>/dev/null; then
        umount "$BINFMT_PROC" 2>/dev/null || true
    fi
}
trap cleanup EXIT INT TERM

prepare_tools() {
    if [ -n "${FAKEROOT_ARM64_LIB:-}" ]; then
        [ -f "$FAKEROOT_ARM64_LIB" ] || die "FAKEROOT_ARM64_LIB not found: $FAKEROOT_ARM64_LIB"
        return 0
    fi
    local cached="${WORK_DIR}/tools/libfakeroot-sysv.so"
    if [ -f "$cached" ]; then
        export FAKEROOT_ARM64_LIB="$cached"
        return 0
    fi
    command -v dpkg-query >/dev/null 2>&1 || die "set FAKEROOT_ARM64_LIB to an arm64 libfakeroot-sysv.so"
    local ver
    ver="$(dpkg-query -W -f='${Version}' fakeroot 2>/dev/null || true)"
    [ -n "$ver" ] || die "set FAKEROOT_ARM64_LIB to an arm64 libfakeroot-sysv.so"
    log "fetching arm64 libfakeroot ${ver}"
    mkdir -p "${WORK_DIR}/tools"
    local deb="${WORK_DIR}/tools/libfakeroot_arm64.deb"
    curl -fsSL --retry 3 \
        "https://deb.debian.org/debian/pool/main/f/fakeroot/libfakeroot_${ver}_arm64.deb" \
        -o "$deb" || die "could not fetch libfakeroot_${ver}_arm64.deb"
    dpkg-deb -x "$deb" "${WORK_DIR}/tools/libfakeroot"
    local so
    so="$(find "${WORK_DIR}/tools/libfakeroot" -name libfakeroot-sysv.so | head -1)"
    [ -f "$so" ] || die "libfakeroot-sysv.so missing from fetched package"
    cp "$so" "$cached"
    chmod 0644 "$cached"
    export FAKEROOT_ARM64_LIB="$cached"
}

prepare_busybox() {
    if [ -n "${BUSYBOX_ARM64:-}" ]; then
        [ -f "$BUSYBOX_ARM64" ] || die "BUSYBOX_ARM64 not found: $BUSYBOX_ARM64"
        export LCDHAT_BUSYBOX_HOST="$BUSYBOX_ARM64"
        return 0
    fi
    local cached="${WORK_DIR}/tools/busybox"
    if [ -f "$cached" ]; then
        export LCDHAT_BUSYBOX_HOST="$cached"
        return 0
    fi
    command -v xzcat >/dev/null 2>&1 || die "set BUSYBOX_ARM64 to an arm64 static busybox"
    log "fetching arm64 busybox-static package index"
    mkdir -p "${WORK_DIR}/tools"
    local index="${WORK_DIR}/tools/Packages-arm64.xz"
    curl -fsSL --retry 3 \
        "https://deb.debian.org/debian/dists/${RELEASE}/main/binary-arm64/Packages.xz" \
        -o "$index" || die "could not fetch the Debian arm64 Packages index"
    local version filename
    version="$(xzcat "$index" | awk '
        $1 == "Package:" && $2 == "busybox-static" { found = 1; next }
        found && $1 == "Version:" { print $2; exit }
    ')"
    filename="$(xzcat "$index" | awk '
        $1 == "Package:" && $2 == "busybox-static" { found = 1; next }
        found && $1 == "Filename:" { print $2; exit }
    ')"
    [ -n "$filename" ] || die "busybox-static is not in the ${RELEASE} arm64 archive"
    log "fetching busybox-static ${version} (${filename})"
    local deb="${WORK_DIR}/tools/busybox-static_arm64.deb"
    curl -fsSL --retry 3 "https://deb.debian.org/debian/${filename}" -o "$deb" \
        || die "could not fetch ${filename}"
    rm -rf "${WORK_DIR}/tools/busybox-extract"
    dpkg-deb -x "$deb" "${WORK_DIR}/tools/busybox-extract"
    local bin
    bin="$(find "${WORK_DIR}/tools/busybox-extract" -type f -name busybox | head -1)"
    [ -f "$bin" ] || die "busybox binary missing from fetched package"
    cp "$bin" "$cached"
    chmod 0755 "$cached"
    export LCDHAT_BUSYBOX_HOST="$cached"
}

inject_target_helpers() {
    install -d "$ROOTFS_DIR/opt/lcdhat-build" "$ROOTFS_DIR/usr/sbin" \
        "$ROOTFS_DIR/etc/apt/apt.conf.d"
    install -m 0444 "$FAKEROOT_ARM64_LIB" "$ROOTFS_DIR${LCDHAT_BUILD_LIB}"
    install -m 0755 "$LCDHAT_BUSYBOX_HOST" "$ROOTFS_DIR${LCDHAT_TARGET_BUSYBOX}"
    cat > "$ROOTFS_DIR/usr/sbin/policy-rc.d" <<'EOF'
#!/bin/sh
exit 101
EOF
    chmod 0755 "$ROOTFS_DIR/usr/sbin/policy-rc.d"
    cat > "$ROOTFS_DIR/etc/apt/apt.conf.d/99-lcdhat-build" <<'EOF'
APT::Sandbox::User "root";
EOF
    chmod 0644 "$ROOTFS_DIR/etc/apt/apt.conf.d/99-lcdhat-build"
}

mount_target() {
    mkdir -p "$ROOTFS_DIR/dev/pts" "$ROOTFS_DIR/dev/shm" "$ROOTFS_DIR/proc"
    local d target
    for d in null zero random urandom tty full console ptmx; do
        # Some minimal build containers have no /dev/console.  The target
        # still has its debootstrap placeholder; only bind what exists.
        [ -e "/dev/$d" ] || continue
        target="$ROOTFS_DIR/dev/$d"
        [ -e "$target" ] || : > "$target"
        if ! mountpoint -q "$target" 2>/dev/null; then
            mount --bind "/dev/$d" "$target"
            MOUNTS+=("$target")
        fi
    done
    if ! mountpoint -q "$ROOTFS_DIR/dev/pts" 2>/dev/null; then
        mount --bind /dev/pts "$ROOTFS_DIR/dev/pts"
        MOUNTS+=("$ROOTFS_DIR/dev/pts")
    fi
    if ! mountpoint -q "$ROOTFS_DIR/dev/shm" 2>/dev/null; then
        mount -t tmpfs tmpfs "$ROOTFS_DIR/dev/shm"
        MOUNTS+=("$ROOTFS_DIR/dev/shm")
    fi
    if ! mountpoint -q "$ROOTFS_DIR/proc" 2>/dev/null; then
        mount -t proc proc "$ROOTFS_DIR/proc"
        MOUNTS+=("$ROOTFS_DIR/proc")
    fi
    ln -sfn /proc/self/fd "$ROOTFS_DIR/dev/fd"
    ln -sfn /proc/self/fd/0 "$ROOTFS_DIR/dev/stdin"
    ln -sfn /proc/self/fd/1 "$ROOTFS_DIR/dev/stdout"
    ln -sfn /proc/self/fd/2 "$ROOTFS_DIR/dev/stderr"
}

unmount_target() {
    local m
    for m in "$ROOTFS_DIR/dev/shm" "$ROOTFS_DIR/dev/pts" \
             "$ROOTFS_DIR/proc" \
             "$ROOTFS_DIR/dev/null" "$ROOTFS_DIR/dev/zero" \
             "$ROOTFS_DIR/dev/random" "$ROOTFS_DIR/dev/urandom" \
             "$ROOTFS_DIR/dev/tty" "$ROOTFS_DIR/dev/full" \
             "$ROOTFS_DIR/dev/console" "$ROOTFS_DIR/dev/ptmx"; do
        if mountpoint -q "$m" 2>/dev/null; then
            umount "$m" 2>/dev/null || umount -l "$m" 2>/dev/null || true
        fi
    done
    MOUNTS=()
}

run_step() {
    local name="$1"; shift || true
    local marker="${STEP_DIR}/${name}.done"
    if [ -f "$marker" ] && [ "${LCDHAT_FORCE:-0}" != "1" ]; then
        log "skip step $name (already done)"
        return 0
    fi
    log "===== step $name ====="
    local fopts=()
    [ -f "$FAKEROOT_STATE" ] && fopts+=(-i "$FAKEROOT_STATE")
    fopts+=(-s "$FAKEROOT_STATE")
    local rc=0
    env LCDHAT_STEP="$name" "$@" FAKEROOTDONTTRYCHOWN=1 \
        fakeroot "${fopts[@]}" -- "$0" -c "$CONFIG" || rc=$?
    if [ "$rc" -ne 0 ]; then
        log "step $name FAILED (rc=$rc)"
        return "$rc"
    fi
    touch "$marker"
    log "step $name done"
}

prepare_tools
prepare_busybox
run_step bootstrap

if [ ! -f "$STEP_DIR/finalize.done" ]; then
    # A previous run leaves the firmware tree on the FAT side.  Put it back
    # while a stage is being rerun, then the code after the stage loop moves
    # it out again for image assembly.
    if [ -d "$BOOT_TREE" ] && \
       [ ! -f "$ROOTFS_DIR/boot/firmware/cmdline.txt" ] && \
       [ ! -f "$ROOTFS_DIR/boot/firmware/kernel8.img" ]; then
        rmdir "$ROOTFS_DIR/boot/firmware" 2>/dev/null || \
            die "boot/firmware mountpoint is not empty"
        mv "$BOOT_TREE" "$ROOTFS_DIR/boot/firmware"
        log "restored boot tree for stage rerun"
    fi

    inject_target_helpers
    mount_target
    run_step debootstrap2

    # The stage loop is deliberately stage/sub-stage granular: each sub-stage
    # is a fakeroot checkpoint, so an interrupted build can resume.
    for stage_entry in $STAGE_LIST; do
        stage_abs="$(realpath "$stage_entry")"
        [ -d "$stage_abs" ] || die "stage not found: $stage_entry"
        for sub in "$stage_abs"/*; do
            [ -d "$sub" ] || continue
            [ -f "$sub/SKIP" ] && { log "skip stage subdir $(basename "$stage_abs")/$(basename "$sub")"; continue; }
            name="sub-$(echo "$(basename "$stage_abs")-$(basename "$sub")" | tr -c 'A-Za-z0-9._-' '_')"
            run_step "$name" \
                LCDHAT_STEP_STAGE_DIR="$stage_abs" \
                LCDHAT_STEP_SUB_STAGE_DIR="$sub"
        done
    done

    run_step finalize
fi

unmount_target

# Move the boot files to the FAT partition tree; the ext4 root filesystem only
# sees an empty /boot/firmware mountpoint.
if [ -f "$ROOTFS_DIR/boot/firmware/cmdline.txt" ] || [ -f "$ROOTFS_DIR/boot/firmware/kernel8.img" ]; then
    rm -rf "$BOOT_TREE"
    mv "$ROOTFS_DIR/boot/firmware" "$BOOT_TREE"
fi
mkdir -p "$ROOTFS_DIR/boot/firmware"
[ -f "$BOOT_TREE/cmdline.txt" ] || die "boot tree was not created"

# The image marker is not keyed by the commit hash, but the archive name is.
# A new commit therefore needs a fresh image even though the rootfs is done.
if [ -f "$STEP_DIR/image.done" ] && \
   [ ! -f "${DEPLOY_DIR}/${ARCHIVE_FILENAME}.img.xz" ]; then
    rm -f "$STEP_DIR/image.done"
fi
run_step image
[ -f "${DEPLOY_DIR}/${ARCHIVE_FILENAME}.img.xz" ] || \
    die "image step did not produce ${ARCHIVE_FILENAME}.img.xz"
log "build finished: ${DEPLOY_DIR}/${ARCHIVE_FILENAME}.img.xz"
