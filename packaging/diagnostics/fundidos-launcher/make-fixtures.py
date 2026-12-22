"""Small, generated MP3 signals. No station audio or profile data."""
from pathlib import Path
import subprocess, sys
root, ffmpeg=map(Path,sys.argv[1:])
for name, freq, length in [('Locucion 05.mp3',449,18.56),('Informativo 05.mp3',679,4)]:
    subprocess.run([str(ffmpeg),'-hide_banner','-loglevel','error','-f','lavfi','-i',f'sine=frequency={freq}:sample_rate=44100:duration={length}', '-codec:a','libmp3lame','-b:a','128k',str(root/name)],check=True)
