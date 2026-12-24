# Maintainer: Johannes Fürwentsches <jfuerwentsches@users.noreply.github.com>
pkgname=tiptoi-cli
pkgver=0.1.0
pkgrel=1
pkgdesc='TUI/CLI für den tiptoi-Stift: Titel ansehen, im Ravensburger-Katalog suchen, aufspielen, entfernen'
arch=('any')
url='https://github.com/jfuerwentsches/tiptoi-cli'
license=('MIT')
depends=('python')
makedepends=('python-build' 'python-installer' 'python-setuptools' 'python-wheel')
optdepends=('mpv: Audio abspielen (alternativ ffmpeg oder libpulse)'
            'ffmpeg: eigene Audiodateien hinzufügen und abspielen')
source=("$pkgname-$pkgver.tar.gz::$url/archive/refs/tags/v$pkgver.tar.gz")
sha256sums=('9a923587ddda0b25f1550785108edddcc659366291a785f5bc52273a8d6c0c8e')

build() {
  cd "$pkgname-$pkgver"
  python -m build --wheel --no-isolation
}

package() {
  cd "$pkgname-$pkgver"
  python -m installer --destdir="$pkgdir" dist/*.whl
  install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
