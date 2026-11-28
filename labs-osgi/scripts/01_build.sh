#!/usr/bin/env bash
# 01 生成骨架 → 注入代码 → 改应用名 → 编译出 .oar
# 依赖：JDK 11 + Maven + 网络（首次会拉 onos-dependencies，约 5~10 分钟）
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"

echo "== 1/5 准备工程目录：$WORK"
mkdir -p "$WORK"
cd "$WORK"

VENDORED_POM="$PROJ/gwarp/pom.xml"

if [ -d "$WORK/gwarp" ]; then
  echo "== 2/5 工程已存在，跳过生成（要重来就 rm -rf $WORK/gwarp）"
  # 仓库里带了 pom 时，提醒一下两边可能不同步，避免"改了仓库 pom 却没生效"的困惑
  if [ -f "$VENDORED_POM" ] && ! cmp -s "$VENDORED_POM" "$WORK/gwarp/pom.xml"; then
    echo "   注意：$WORK/gwarp/pom.xml 与仓库里的 pom.xml 不一致，本次用的是前者"
    echo "        想让仓库版本生效：rm -rf $WORK/gwarp 后重跑本脚本"
  fi
elif [ -f "$VENDORED_POM" ]; then
  # 首选路径：直接拿仓库内的 pom，不联网、不依赖 onos-create-app，clone 即可编译
  echo "== 2/5 使用仓库内 $VENDORED_POM 构造工程（免 archetype）"
  mkdir -p "$WORK/gwarp/src/main/java/com/synx/gwarp"
  cp "$VENDORED_POM" "$WORK/gwarp/pom.xml"
else
  echo "== 2/5 仓库里没有 pom.xml，回退到 onos-create-app 生成骨架"
  if [ ! -x "$WORK/onos-create-app" ]; then
    curl -fsSL -o onos-create-app \
      "https://raw.githubusercontent.com/opennetworkinglab/onos/onos-2.7/tools/dev/bin/onos-create-app" \
      || { echo "下载失败，检查网络或代理"; exit 1; }
    chmod +x onos-create-app
  fi
  # -B 是 maven 的 batch 模式，避免 archetype 交互式确认
  ./onos-create-app app com.synx gwarp 1.0 com.synx.gwarp -B \
    || { echo; echo "脚手架失败。手工替代命令："; \
         echo "  mvn archetype:generate -B -DarchetypeGroupId=org.onosproject \\"; \
         echo "    -DarchetypeArtifactId=onos-app-archetype -DarchetypeVersion=2.7.0 \\"; \
         echo "    -DgroupId=com.synx -DartifactId=gwarp -Dversion=1.0 -Dpackage=com.synx.gwarp"; \
         exit 1; }
fi

cd "$WORK/gwarp"
echo "== 3/5 注入 GwArpComponent.java，移除模板自带的 AppComponent.java"
SRC="$PROJ/gwarp/src/main/java/com/synx/gwarp/GwArpComponent.java"
[ -f "$SRC" ] || { echo "找不到 $SRC"; exit 1; }
mkdir -p src/main/java/com/synx/gwarp
cp "$SRC" src/main/java/com/synx/gwarp/GwArpComponent.java
rm -f src/main/java/com/synx/gwarp/AppComponent.java
# 模板自带的单元测试引用的是 AppComponent，不删掉会在 testCompile 阶段报 cannot find symbol
rm -f src/test/java/com/synx/gwarp/AppComponentTest.java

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
# 模板默认写的是 "Foo App" / "Foo, Inc."，会原样进 app.xml，答辩时不好看
for tag, val in (('title', 'Gateway ARP Responder'),
                 ('origin', 'SYNX'),
                 ('readme', 'Answers ARP requests for configured gateway IPs and blocks further processing.')):
    if f'<onos.app.{tag}>' in s:
        s = re.sub(rf'<onos\.app\.{tag}>.*?</onos\.app\.{tag}>',
                   f'<onos.app.{tag}>{val}</onos.app.{tag}>', s, flags=re.S)
open(p, 'w', encoding='utf-8').write(s)
for tag in ('name', 'title', 'origin'):
    m = re.search(rf'<onos\.app\.{tag}>(.*?)</onos\.app\.{tag}>', s, flags=re.S)
    print(f"    onos.app.{tag} =", m.group(1).strip() if m else "未写入")
PY

echo "== 5/5 编译（首次会下载依赖，请耐心）"
mvn -q -B clean install -Dmaven.test.skip=true || { echo "编译失败，先看上面第一条 ERROR"; exit 1; }

OAR=$(ls -1 target/*.oar 2>/dev/null | head -1 || true)
[ -n "$OAR" ] || { echo "没生成 .oar，检查 packaging 是否为 bundle"; exit 1; }

echo
echo "---- 产物校验（这一步别跳过）----"
echo "OAR: $PWD/$OAR"
python3 - "$OAR" "$APP_NAME" <<'PY'
import sys, zipfile
import xml.etree.ElementTree as ET

oar, expect = sys.argv[1], sys.argv[2]
z = zipfile.ZipFile(oar)
names = z.namelist()
appxml = [n for n in names if n.endswith('app.xml')]
if not appxml:
    print("!! OAR 里没有 app.xml，装到 ONOS 后不会注册应用名"); sys.exit(1)

# ONOS 2.7 的 app.xml 是属性式：<app name="..." version="..." origin="..."/>
root = ET.fromstring(z.read(appxml[0]).decode('utf-8', 'ignore'))
got = {k: root.get(k) for k in ('name', 'version', 'origin', 'title')}
for k, v in got.items():
    print(f"    app.xml {k:8s} = {v}")
print("    bundle      =", [n for n in names if n.endswith('.jar')])

if got['name'] != expect:
    print(f"!! 应用名不匹配：期望 {expect}，实际 {got['name']}")
    print("   装进去会激活不到，检查 pom 的 onos.app.name")
    sys.exit(1)
print("   应用名校验通过")
PY
echo
echo "下一步：bash scripts/02_deploy.sh"
