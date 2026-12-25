# Halka Recorder

Slow Windows laptop ke liye ek bilkul halka screen recorder. OBS ki jagah, jab OBS ki
recording laggy aur atak kar aati ho.

![App ki window](screenshot.png)

## Kya kya hai

- Poori screen, doosri screen, ya mouse se chuna hua area
- PC ki awaaz aur mic, ek saath ya alag alag
- Mouse ka arrow video mein dikhta hai, recorder ki apni window nahi dikhti (Windows 10 2004 se)
- Pause aur resume, `Ctrl+Alt+R` se record / stop, `Ctrl+Alt+P` se pause
- **10 sec test** button: aapke PC par CPU aur chhoote frame naap kar batata hai
- PC achanak band ho jaye to bhi tab tak ki video chalti hai, sirf aakhri kuchh second jaate hain

## Install

Windows 10 ya 11, 64-bit.

1. [Python](https://www.python.org/downloads/windows/) 3.12, 3.13 ya 3.14 (64-bit) install karo.
2. Ye repo download karke `install.bat` chalao. Ek hi baar karna hai.
3. Ab se `start.bat` par double click karo.

Bina Python wali `.exe` banani ho to `install.bat` ke baad `build_exe.bat` chalao. App
`dist\HalkaRecorder` mein milegi.

Videos `Videos\Halka Recorder` mein MP4 bankar aati hain. Settings aur log
`%APPDATA%\HalkaRecorder` mein rehte hain.

## Halka kyun hai

| Kaam | Kaise |
| --- | --- |
| Screen uthana | `dxcam` (Desktop Duplication) sirf tab frame deta hai jab screen par kuchh badla ho |
| Rang badalna | Seedha BGRA se NV12, beech mein OpenCV ya extra copy nahi |
| Encode | Pehle graphics chip ka encoder (Intel Quick Sync, AMD, NVIDIA, Media Foundation), warna x264 `ultrafast` |
| Awaaz | `PyAudioWPatch` se WASAPI loopback, ghadi ke hisaab se jagah par |
| Bojh badhe to | Frame chhoota hai, par PC jam nahi hota aur awaaz aage peeche nahi hoti |

Video hamesha constant frame rate mein hai, B-frames nahi hain aur har 2 second mein
keyframe hai, isliye CapCut jaise editor mein aaram se chalti hai.

CPU ka kharcha, 1080p 30 fps, 4 core ke cloud computer par, bina hardware encoder ke
(poore PC ka hissa):

| Screen par | CPU |
| --- | --- |
| Kuchh nahi badal raha | 3.7% |
| Typing | 4.5% |
| Poori screen scroll | 8.2% |

Is naap mein screen uthane ka kaam nakli tha, kyunki dxcam sirf asli Windows par chalta hai.
Apne PC ka asli number **10 sec test** se dekho.

## Code

| File | Kaam |
| --- | --- |
| `recorder/app.py` | Window, settings, shortcut |
| `recorder/engine.py` | Recording: ek thread screen dekhta hai, ek file likhta hai |
| `recorder/capture.py` | dxcam, aur wo na chale to GDI |
| `recorder/cursor.py` | Mouse ka arrow |
| `recorder/audio.py` | PC ki awaaz, mic, aur dono ka sync |
| `recorder/encoder.py` | Encoder chunna aur MP4 likhna |
| `recorder/winapi.py` | Windows ke calls |

Awaaz ke test: `python -m unittest`

Libraries: [dxcam](https://pypi.org/project/dxcam/), [av](https://pypi.org/project/av/),
[PyAudioWPatch](https://pypi.org/project/PyAudioWPatch/), [numpy](https://pypi.org/project/numpy/).
