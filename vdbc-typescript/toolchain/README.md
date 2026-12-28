# The toolchain packages for npm

This folder builds `@vecdsl/toolchain` and its five packages for the operating systems. If you want to use them, read
[package/README.md](package/README.md).

You need an Eclipse Temurin JDK 21 for your system:

```bash
python vdbc-typescript/toolchain/tools/build_package.py --jar vecdsl-cli/target/vecdsl-cli.jar --jdk <folder of the JDK> --meta
node --test "vdbc-typescript/toolchain/test/*.test.mjs"
```

The packages are written to `build/`. `.github/workflows/release.yml` builds all five for a release.
