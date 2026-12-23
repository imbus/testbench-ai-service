#!/usr/bin/env bash
# Render an HTML file as the TestBench client shows it (Sferyx editor) into a PNG.
# Usage: render_tb_html.sh in.html out.png [width]
# Override the defaults with SFERYX_JAR and JDK_HOME.
set -euo pipefail

SFERYX_JAR="${SFERYX_JAR:-C:/Program Files/imbus/iTBClient_aktuell/lib/htmleditorenterprise-21.0.jar}"
JDK_HOME="${JDK_HOME:-C:/Program Files/Eclipse Adoptium/jdk-8.0.482.8-hotspot}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD="${TMPDIR:-${TEMP:-/tmp}}/render-tb-html"
mkdir -p "$BUILD"

case "$(uname -s)" in
  MINGW* | MSYS* | CYGWIN*)
    SEP=';'
    # java gets the classpath as one string: MSYS converts no /c/... path inside it.
    BUILD="$(cygpath -m "$BUILD")" ;;
  *) SEP=':' ;;
esac

if [ ! -f "$BUILD/RenderTbHtml.class" ] || [ "$HERE/RenderTbHtml.java" -nt "$BUILD/RenderTbHtml.class" ]; then
  "$JDK_HOME/bin/javac" -nowarn -cp "$SFERYX_JAR" -d "$BUILD" "$HERE/RenderTbHtml.java"
fi
"$JDK_HOME/bin/java" -cp "$SFERYX_JAR$SEP$BUILD" RenderTbHtml "$@"
