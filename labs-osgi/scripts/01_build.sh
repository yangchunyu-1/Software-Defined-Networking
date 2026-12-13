#!/usr/bin/env bash
# 01 同步工程源码/配置 → 执行 JUnit 单元测试 → 编译打包出 .oar
# 依赖：JDK 11 + Maven
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"

echo "== 1/5 准备工程目录：$WORK"
mkdir -p "$WORK/gwarp"

VENDORED_POM="$PROJ/gwarp/pom.xml"
if [ -f "$VENDORED_POM" ]; then
  echo "== 2/5 同步仓库内 $VENDORED_POM 到 $WORK/gwarp/pom.xml"
  cp -f "$VENDORED_POM" "$WORK/gwarp/pom.xml"
else
  echo "找不到 $VENDORED_POM"; exit 1
fi

cd "$WORK/gwarp"
echo "== 3/5 同步全部 Java 源码、WEB-INF 配置与 JUnit 单测"
rm -rf src
mkdir -p src/main/java
cp -rf "$PROJ/gwarp/src/main/"* src/main/
if [ -d "$PROJ/gwarp/src/test" ]; then
  mkdir -p src/test
  cp -rf "$PROJ/gwarp/src/test/"* src/test/
fi

echo "== 4/5 对齐 pom 里的应用元数据（onos.app.name 就是 app activate 认的名字）"
python3 - "$APP_NAME" <<'PY'
import re, sys
app = sys.argv[1]
p = 'pom.xml'
s = open(p, encoding='utf-8').read()
if '<onos.app.name>' in s:
    s = re.sub(r'<onos.app.name>.*?</onos.app.name>',
               f'<onos.app.name>{app}</onos.app.name>', s, flags=re.S)
else:
    s = s.replace('<properties>', f'<properties>\n        <onos.app.name>{app}</onos.app.name>', 1)
open(p, 'w', encoding='utf-8').write(s)
for tag in ('name', 'title', 'origin'):
    m = re.search(rf'<onos\.app\.{tag}>(.*?)</onos\.app\.{tag}>', s, flags=re.S)
    print(f"    onos.app.{tag} =", m.group(1).strip() if m else "未写入")
PY

echo "== 5/5 执行 JUnit 单元测试并编译打包 .oar"
mvn -B clean install || { echo "编译或单测失败，先看上面第一条 ERROR"; exit 1; }

OAR=$(ls -1 target/*.oar 2>/dev/null | head -1 || true)
[ -n "$OAR" ] || { echo "没生成 .oar，检查 packaging 是否为 bundle"; exit 1; }

echo
echo "---- 产物校验（这一步别跳过）----"
echo "OAR: $PWD/$OAR"
python3 - "$OAR" "$APP_NAME" <<'PY'
import io, sys, zipfile
import xml.etree.ElementTree as ET

oar, expect = sys.argv[1], sys.argv[2]
z = zipfile.ZipFile(oar)
names = z.namelist()
appxml = [n for n in names if n.endswith('app.xml')]
if not appxml:
    print("!! OAR 里没有 app.xml，装到 ONOS 后不会注册应用名"); sys.exit(1)

root = ET.fromstring(z.read(appxml[0]).decode('utf-8', 'ignore'))
got = {k: root.get(k) for k in ('name', 'version', 'origin', 'title')}
for k, v in got.items():
    print(f"    app.xml {k:8s} = {v}")
jars = [n for n in names if n.endswith('.jar')]
print("    bundle      =", jars)

if jars:
    jz = zipfile.ZipFile(io.BytesIO(z.read(jars[0])))
    has_web = 'WEB-INF/web.xml' in jz.namelist()
    print(f"    web.xml     = {has_web}")

if got['name'] != expect:
    print(f"!! 应用名不匹配：期望 {expect}，实际 {got['name']}")
    sys.exit(1)
print("   应用名与 OAR 结构校验通过")
PY
echo
echo "下一步：bash scripts/02_deploy.sh"
