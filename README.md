# Sync Data Tool

Tool Python nho de sync du lieu mot chieu tu o local tren may remote sang o dia mang. Mac dinh tool chi copy file moi hoac file da thay doi, giup tranh copy lai toan bo du lieu sau moi lan chay Robot Framework.

## Chay nhanh

Mo GUI:

```powershell
python .\sync_gui.py
```

Hoac double-click `run_gui.bat`.

Trong GUI, chon `Source`, `Destination`, thiet lap `Sync every`, bam `Start monitor`. App se sync lap lai cho den khi bam `Stop` hoac dong cua so.
Co the bam `Help` trong app de xem huong dan tieng Anh ngan gon ve workflow, cac nut va options.
Co the luu nhieu profile, import/export profile JSON, bam `Preview` de dry-run, va bam `Sync now` de sync ngay lap tuc khi monitor dang chay.
Co the bat `Start with Windows` va `Auto monitor on open` de may remote tu dong sync sau khi dang nhap.

Build GUI thanh file exe:

```powershell
.\build_exe.bat
```

File exe se nam o:

```text
dist\RemoteDataSync.exe
```

Khi tao tag dang `v1.1.0` va push len GitHub, GitHub Actions se tu build exe va attach vao Release.

Chay CLI mot lan:

```powershell
python .\sync_tool.py --source "C:\remote_data\robot_output" --destination "Z:\shared_data\robot_output"
```

Xem truoc cac file se copy ma chua thay doi gi:

```powershell
python .\sync_tool.py --source "C:\remote_data\robot_output" --destination "Z:\shared_data\robot_output" --dry-run
```

Mirror dung thu muc source sang destination, bao gom xoa file o destination neu source khong con:

```powershell
python .\sync_tool.py --source "C:\remote_data\robot_output" --destination "Z:\shared_data\robot_output" --delete
```

Chay tu dong moi 60 giay:

```powershell
python .\sync_tool.py --source "C:\remote_data\robot_output" --destination "Z:\shared_data\robot_output" --interval 60
```

## Dung file config

Sua `sync_config.example.json`, sau do chay:

```powershell
python .\sync_tool.py --config .\sync_config.example.json
```

## Goi y dung voi Robot Framework

Chay Robot Framework ghi output vao o local truoc:

```powershell
robot --outputdir "C:\remote_data\robot_output" .\tests
```

Sau khi test xong, sync sang o mang:

```powershell
python .\sync_tool.py --source "C:\remote_data\robot_output" --destination "Z:\shared_data\robot_output"
```

## Tuy chon huu ich

- `--dry-run`: xem truoc thao tac.
- `--delete`: xoa file o destination neu source khong con file do.
- `--checksum`: so sanh bang SHA-256, chinh xac hon nhung cham hon vi phai doc noi dung file.
- `--exclude "*.tmp"`: bo qua file hoac thu muc theo glob pattern, co the dung nhieu lan.
- `--interval 60`: chay lap lai sau moi 60 giay.
- `--retries 5 --retry-delay 3`: tang retry khi o mang hay chap chon.
- `--stable-seconds 2`: doi file on dinh truoc khi copy de tranh file dang duoc Robot Framework ghi do.

## Ghi chu

Tool copy qua file tam roi replace vao destination de giam rui ro file bi ghi do khi mang lag. Mac dinh no so sanh bang size va modified time voi sai so nho de phu hop voi o mang Windows.
Tool se chan cau hinh source/destination trung nhau hoac long nhau de giam rui ro sync nham.

GUI tu luu setting vao `%APPDATA%\RemoteDataSync\settings.json` sau khi bam Start hoac dong app.
Log duoc ghi vao `%APPDATA%\RemoteDataSync\logs\sync.log`.

## Test

```powershell
python -m unittest discover -s tests
```
