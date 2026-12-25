# LiteReco

LiteReco slow Windows laptop ke liye ek bilkul halka screen recorder hai. OBS ki jagah,
jab OBS ki recording laggy aur atak kar aati ho.

Pehle is app ka naam Halka Recorder tha.

![LiteReco ki window](screenshot.png)

## LiteReco mein kya kya hai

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
`dist\LiteReco\LiteReco.exe` par milegi. Kahin aur le jaani ho to poora `LiteReco` folder
le jao, sirf `.exe` nahi.

Videos `Videos\LiteReco` mein MP4 bankar aati hain. Settings aur log
`%APPDATA%\LiteReco` mein rehte hain.

## LiteReco halka kyun hai

| Kaam | Kaise |
| --- | --- |
| Screen uthana | `dxcam` (Desktop Duplication) sirf tab frame deta hai jab screen par kuchh badla ho |
| Ruki screen | Encoder jagta hi nahi. "Kuchh nahi badla" wala frame app khud likhti hai, sirf 11 byte ka |
| Typing, mouse | Poora frame nahi, sirf badle hue 16x16 ke tukde file mein jaate hain |
| Rang badalna | Sirf badli hui lines, seedha BGRA se NV12 |
| Encode | Pehle graphics chip ka encoder (Intel Quick Sync, AMD, NVIDIA, Media Foundation), warna x264 `ultrafast` |
| Awaaz | `PyAudioWPatch` se WASAPI loopback, ghadi ke hisaab se jagah par |
| Bojh badhe to | Frame chhoota hai, par PC jam nahi hota aur awaaz aage peeche nahi hoti |

Video hamesha constant frame rate mein hai, B-frames nahi hain aur har 2 se 5 second mein
keyframe hai, isliye CapCut jaise editor mein aaram se chalni chahiye.

CPU ka kharcha, 1080p 30 fps, 4 core ke cloud computer par, bina hardware encoder ke
(poore PC ka hissa). Dono version ek hi tareeke se naape gaye:

| Screen par | 1.0 | 2.0 |
| --- | --- | --- |
| Kuchh nahi badal raha | 4.1% | 1.1% |
| Typing | 5.0% | 1.7% |
| Sirf mouse chal raha | 8.0% | 1.8% |
| Poori screen lagataar scroll | 8.5% | 7.8% |

Is naap mein screen uthane ka kaam nakli tha, kyunki dxcam sirf asli Windows par chalta hai.
Apne PC ka asli number **10 sec test** se dekho. Poori screen ka video ya game record karna ho
aur PC bahut slow ho, to FPS mein **15 fps** chuno.

## Code

| File | Kaam |
| --- | --- |
| `LiteReco.pyw` | App yahin se shuru hoti hai |
| `recorder/app.py` | Window, settings, shortcut |
| `recorder/engine.py` | Recording: ek thread screen dekhta hai, ek file likhta hai |
| `recorder/capture.py` | dxcam, aur wo na chale to GDI |
| `recorder/cursor.py` | Windows se mouse ka arrow lena |
| `recorder/pointer.py` | Arrow ko frame par banana |
| `recorder/audio.py` | PC ki awaaz, mic, aur dono ka sync |
| `recorder/encoder.py` | Encoder chunna aur MP4 likhna |
| `recorder/compare.py` | Dhundhna ki screen par kya badla |
| `recorder/stillframes.py` | Encoder ko jagaye bina ruke hue ya zara se badle frame likhna |
| `recorder/winapi.py` | Windows ke calls |

Test: `python -m unittest`

Libraries: [dxcam](https://pypi.org/project/dxcam/), [av](https://pypi.org/project/av/),
[PyAudioWPatch](https://pypi.org/project/PyAudioWPatch/), [numpy](https://pypi.org/project/numpy/).
