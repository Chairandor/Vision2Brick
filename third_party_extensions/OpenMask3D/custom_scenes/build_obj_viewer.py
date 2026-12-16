"""Bundle pinned official Three.js scripts into a single offline HTML file."""
from pathlib import Path

from .complete_instance import DESTINATION
from .prepare import ROOT


def main():
    vendor = ROOT / 'resources/tools/obj_viewer'
    source = Path(__file__).with_name('obj_texture_viewer.html').read_text()
    names = ['three.min.js', 'OBJLoader.js', 'MTLLoader.js', 'OrbitControls.js']
    scripts = '\n'.join('<script>\n' + (vendor / name).read_text().replace('</script', '<\\/script') +
                        '\n</script>' for name in names)
    license_text = (vendor / 'LICENSE').read_text().replace('--', '- -')
    result = source.replace('<!-- VENDOR_SCRIPTS -->', '<!--\n' + license_text + '\n-->\n' + scripts)
    destination = DESTINATION / 'obj_texture_viewer.html'
    destination.write_text(result, encoding='utf-8')
    print(destination, destination.stat().st_size)


if __name__ == '__main__':
    main()
