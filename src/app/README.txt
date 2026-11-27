PilgrimAI app icons  (Temple icons by Magnific - Flaticon)
https://www.flaticon.com/free-icons/temple

INSTALL (PowerShell) - run from the repo root:
    Expand-Archive -Path C:\Users\lokes\Downloads\pilgrimai-icons.zip -DestinationPath src\app -Force

VERIFY:
    certutil -dump src\app\icon.png

  A good file starts:  89 50 4e 47 ...  and is about 8,354 bytes.
  The old Om-pin was 24,334 bytes (0x5f0e). If you still see 5f0e, the copy did not land.

WHY A ZIP INSTEAD OF A PATCH:
  .gitattributes declares  *.png filter=lfs  and  *.ico filter=lfs .
  On a machine with git-lfs installed, git re-encodes binaries through the LFS
  clean filter, so identical bytes hash differently and byte-exact binary
  patches can never apply. Copying files sidesteps that entirely.
