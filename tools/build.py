"""Builds the firmware from the stock image in one go and checks that the result is the one that was tested on the controller.
usage: python tools/build.py            needs firmware/2c_wired_v106.dat, see README.md for where to get it"""
import hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); ROOT = os.path.dirname(HERE); FW = os.path.join(ROOT, 'firmware')
import mkbase, mkplayer
STOCK, BASE, OUT = (os.path.join(FW, '2c_wired_v106%s.dat' % x) for x in ('', '_base', '_music_clean'))
TESTED = {STOCK: 'f7f8b029ddf263898856be844bfd35ee51b7b31956cce85aef53863a7c0ff8ce',
          BASE: '755ae988b311ab43997d0f24d484e7ea96bd499fec171dacb4b59ff526f5bbeb',
          OUT: '9d12e8a5db05144d478723214e5c8c6891d93a4456030aa6f263b2a76b6a0d11'}
def check(f, stop):
    got = hashlib.sha256(open(f, 'rb').read()).hexdigest(); same = got == TESTED[f]; print('%-30s SHA-256 %s %s' % (os.path.basename(f), got, 'as tested' if same else 'NOT the tested one'))
    if not same and stop: sys.exit('This is not the stock firmware v1.06 that the patches were made for.')
    return same
if __name__ == '__main__':
    if not os.path.exists(STOCK): sys.exit('Put the stock firmware v1.06 into %s first, see README.md.' % STOCK)
    check(STOCK, True); mkbase.build(STOCK, BASE); check(BASE, False)
    mkplayer.build(json.load(open(os.path.join(ROOT, 'song', 'music.json'))), OUT); sys.exit(not check(OUT, False))
