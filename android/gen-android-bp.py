#!/usr/bin/env python3
# Copyright 2026 Mateus Seiboth
# SPDX-License-Identifier: Apache-2.0
"""Writes Android.bp and android/gen/ for FreeRDP's server pieces from a CMake build.

  android/configure-server.sh <build>            (NDK, x86_64)
  android/configure-server.sh <build-arm64> -DANDROID_ABI=arm64-v8a
  android/gen-android-bp.py <build> [<build-arm64>]

The source lists, defines and per file SIMD flags come from compile_commands.json; the headers
CMake generates (version, build flags, config) are copied to android/gen/. Sources only one
architecture builds (SSE, AVX2, NEON) land in that architecture's block.
"""
import json
import os
import re
import shutil
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "android" / "gen"

# CMake targets folded into each Soong module, in link order (dependents first).
MODULES = OrderedDict([
    ("libfreerdp3_shadow_android", ["freerdp-shadow", "freerdp-shadow-subsystem"]),
    ("libfreerdp3_server_android", ["freerdp-server"]),
    ("libfreerdp3_server_channels_android", [
        "freerdp-channels-server", "rdpgfx-server", "disp-server", "cliprdr-server", "drdynvc-server",
        "remdesk-server", "remdesk-common", "rdpsnd-server", "rdpsnd-common", "encomsp-server",
    ]),
    ("libfreerdp3_android", ["freerdp", "freerdp-codecs", "freerdp-primitives"]),
    ("libwinpr3_tools_android", ["winpr-tools"]),
    ("libwinpr3_android", ["winpr"]),
])

# Generated directories of the build tree, and where their copies live in the source tree.
GENERATED_DIRS = [("winpr/include", "android/gen/winpr/include"), ("include", "android/gen/include"), ("", "android/gen")]

ARCHES = {"x86_64": "x86_64", "arm64-v8a": "arm64"}

CFLAGS = [
    "-fvisibility=hidden",
    "-fsigned-char",
    "-Wno-error",
    "-Wno-unused-parameter",
    "-Wno-missing-field-initializers",
    "-Wno-sign-compare",
    "-Wno-implicit-fallthrough",
    "-Wno-unused-function",
    "-Wno-pointer-arith",
    "-Wno-unknown-pragmas",
    "-Wno-gnu-zero-variadic-macro-arguments",
    "-Wno-incompatible-pointer-types-discards-qualifiers",
    "-Wno-cast-function-type-mismatch",
    "-Wno-unused-but-set-variable",
    "-Wno-null-pointer-subtraction",
    "-Wno-format",
]


def target_of(command):
    out = re.search(r" -o (\S+)", command).group(1)
    return re.search(r"CMakeFiles/([^/]+)\.dir", out).group(1)


def split_flags(command, build):
    """Defines, include dirs (source relative) and -m flags of one compile command."""
    words = command.split()
    defines, includes, machine = [], [], []
    i = 0
    while i < len(words):
        w = words[i]
        if w.startswith("-D") and w not in ("-DANDROID", "-DNDEBUG", "-D_FORTIFY_SOURCE=2"):
            defines.append(w.replace('\\"', '"'))
        elif w == "-isystem":
            i += 1
        elif w.startswith("-I"):
            includes.append(map_include(w[2:], build))
        elif w.startswith("-m") and w not in ("-m64",):
            machine.append(w)
        i += 1
    return tuple(defines), [x for x in includes if x], tuple(machine)


def map_include(path, build):
    path = path.rstrip("/").removesuffix("/.")
    for sub, dest in GENERATED_DIRS:
        b = str(build / sub).rstrip("/") if sub else str(build)
        if path == b:
            return dest
    if path.startswith(str(ROOT)):
        # Soong wants clean paths: no "..", no trailing "."
        return os.path.normpath(str(Path(path).relative_to(ROOT)))
    return None


def collect(build):
    commands = json.loads((build / "compile_commands.json").read_text())
    groups = {name: OrderedDict() for name in MODULES}
    includes = {name: [] for name in MODULES}
    owner = {t: name for name, targets in MODULES.items() for t in targets}
    seen = set()
    for entry in commands:
        name = owner.get(target_of(entry["command"]))
        if not name:
            continue
        defines, incs, machine = split_flags(entry["command"], build)
        src = str(Path(entry["file"]).relative_to(ROOT))
        # CMake compiles some files into two targets; one copy in the final library is enough.
        if src in seen:
            continue
        seen.add(src)
        groups[name].setdefault((defines, machine), []).append(src)
        for inc in incs:
            if inc not in includes[name]:
                includes[name].append(inc)
    return groups, includes


def copy_generated(build):
    if GEN.exists():
        shutil.rmtree(GEN)
    for sub, dest in GENERATED_DIRS[:2]:
        for header in (build / sub).rglob("*.h"):
            if "CMakeFiles" in header.parts:
                continue
            target = ROOT / dest / header.relative_to(build / sub)
            target.parent.mkdir(parents=True, exist_ok=True)
            text = header.read_text()
            text = text.replace(str(build), "build").replace(str(ROOT), ".")
            target.write_text(neutral(text))


# Build flag strings would name one ABI and the NDK's compiler; Soong builds with others.
NEUTRAL = [
    (r'(#define \w+_CFLAGS) ".*"', r'\1 ""'),
    (r'(#define \w+_COMPILER_VERSION) ".*"', r'\1 ""'),
    (r'(#define \w+_TARGET_ARCH) ".*"', r'\1 "android"'),
]


def neutral(text):
    for pattern, replacement in NEUTRAL:
        text = re.sub(pattern, replacement, text)
    return text


def bp_quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def bp_list(items, indent):
    pad = " " * indent
    if not items:
        return "[]"
    return "[\n" + "".join(f"{pad}    {bp_quote(x)},\n" for x in items) + f"{pad}]"


def main(builds):
    arch_builds = {}
    for b in builds:
        build = Path(b).resolve()
        abi = re.search(r"--target=(\w+)-", (json.loads((build / "compile_commands.json").read_text())[0]["command"])).group(1)
        arch_builds[{"x86_64": "x86_64", "aarch64": "arm64"}[abi]] = build
    first = next(iter(arch_builds.values()))
    copy_generated(first)

    collected = {arch: collect(build) for arch, build in arch_builds.items()}
    out = [HEADER]
    for name in MODULES:
        out.append(module(name, {arch: c[0][name] for arch, c in collected.items()}, collected[next(iter(collected))][1][name]))
    (ROOT / "Android.bp").write_text("\n".join(out))


def module(name, per_arch, includes):
    """One static library, plus a helper per SIMD flag set, which it folds in whole."""
    arches = list(per_arch)
    plain = {arch: [] for arch in arches}
    simd = OrderedDict()
    defines = []
    for arch, groups in per_arch.items():
        for (defs, machine), srcs in groups.items():
            defines += [d for d in defs if d not in defines]
            if machine:
                simd.setdefault((machine, arch), []).extend(srcs)
            else:
                plain[arch].extend(srcs)
    common = sorted(set.intersection(*(set(v) for v in plain.values()))) if plain else []
    only = {arch: sorted(set(v) - set(common)) for arch, v in plain.items()}

    helpers = []
    text = []
    for i, ((machine, arch), srcs) in enumerate(simd.items()):
        helper = f"{name}_{arch}_{'_'.join(m.lstrip('-').replace('.', '') for m in machine)}"
        helpers.append((arch, helper))
        text.append(f"""cc_library_static {{
    name: "{helper}",
    defaults: ["freerdp3_android_defaults"],
    srcs: {bp_list(sorted(srcs), 4)},
    cflags: {bp_list(list(defines) + list(machine), 4)},
    local_include_dirs: {bp_list(includes, 4)},
    enabled: false,
    arch: {{
        {arch}: {{
            enabled: true,
        }},
    }},
}}
""")
    arch_block = ""
    for arch in arches:
        extra_srcs = only.get(arch, [])
        extra_libs = [h for a, h in helpers if a == arch]
        if not extra_srcs and not extra_libs:
            continue
        arch_block += f"        {arch}: {{\n"
        if extra_srcs:
            arch_block += f"            srcs: {bp_list(extra_srcs, 12)},\n"
        if extra_libs:
            arch_block += f"            whole_static_libs: {bp_list(extra_libs, 12)},\n"
        arch_block += "        },\n"
    text.append(f"""cc_library_static {{
    name: "{name}",
    defaults: ["freerdp3_android_defaults"],
    srcs: {bp_list(common, 4)},
    cflags: {bp_list(defines, 4)},
    local_include_dirs: {bp_list(includes, 4)},
{"    arch: {\n" + arch_block + "    },\n" if arch_block else ""}}}
""")
    return "\n".join(text)


HEADER = f"""// FreeRDP's server pieces for Android: WinPR, libfreerdp (codecs and primitives included),
// the server channels, server common and the shadow server library without a platform
// subsystem (the app supplies one, see packages/apps/PcRemote).
//
// Generated by android/gen-android-bp.py from a CMake build configured by
// android/configure-server.sh; regenerate after changing sources or options.
// TLS and crypto come from the platform's BoringSSL.

package {{
    default_applicable_licenses: ["external_freerdp_license"],
    default_visibility: [
        "//external/freerdp:__subpackages__",
        "//packages/apps/PcRemote:__subpackages__",
    ],
}}

license {{
    name: "external_freerdp_license",
    visibility: [":__subpackages__"],
    license_kinds: ["SPDX-license-identifier-Apache-2.0"],
    license_text: ["LICENSE"],
}}

cc_library_headers {{
    name: "libfreerdp3_android_headers",
    export_include_dirs: [
        "include",
        "winpr/include",
        "android/gen/include",
        "android/gen/winpr/include",
    ],
    compile_multilib: "64",
}}

cc_defaults {{
    name: "freerdp3_android_defaults",
    compile_multilib: "64",
    c_std: "gnu11",
    cflags: {bp_list(CFLAGS, 4)},
    header_libs: ["libfreerdp3_android_headers"],
    export_header_lib_headers: ["libfreerdp3_android_headers"],
    shared_libs: [
        "libcrypto",
        "libssl",
        "liblog",
        "libmediandk",
    ],
    export_shared_lib_headers: ["libcrypto", "libssl"],
}}
"""

if __name__ == "__main__":
    main(sys.argv[1:])
