#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR arguments, int show) {
    wchar_t root[32768], python[32768], script[32768], data[32768], command[32768];
    DWORD length = GetModuleFileNameW(NULL, root, 32768);
    if (!length || length >= 32768) return 1;
    wchar_t *end = wcsrchr(root, L'\\');
    if (!end) return 1;
    *end = L'\0';
    if (2 * wcslen(root) + wcslen(arguments) + 180 >= 32768) {
        MessageBoxW(NULL, L"Слишком длинный путь к программе.", L"МикроТест", MB_OK | MB_ICONERROR);
        return 1;
    }
    swprintf(python, 32768, L"%ls\\runtime\\pythonw.exe", root);
    swprintf(script, 32768, L"%ls\\app\\portable_main.py", root);
    swprintf(data, 32768, L"%ls\\data", root);
    swprintf(command, 32768, L"\"%ls\" \"%ls\" %ls", python, script, arguments);
    SetEnvironmentVariableW(L"MICROTEST_DATA_DIR", data);
    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE", L"1");
    STARTUPINFOW startup = {0};
    PROCESS_INFORMATION process = {0};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, root, &startup, &process)) {
        wchar_t message[512];
        swprintf(message, 512, L"Не удалось запустить программу (код %lu).\nРаспакуйте ZIP полностью, сохранив папки runtime, vendor и app рядом с MicroTest.exe.", GetLastError());
        MessageBoxW(NULL, message, L"МикроТест", MB_OK | MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD result = 1;
    GetExitCodeProcess(process.hProcess, &result);
    CloseHandle(process.hProcess);
    return (int)result;
}
