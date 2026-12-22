using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

namespace PrmPassLauncher
{
    internal static class Program
    {
        private const int ATTACH_PARENT_PROCESS = -1;

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AttachConsole(int dwProcessId);

        [STAThread]
        private static int Main(string[] args)
        {
            bool isCheck = HasFlag(args, "--check");
            bool isVersion = HasFlag(args, "--version");
            bool cliMode = isCheck || isVersion;

            if (cliMode && !Console.IsOutputRedirected)
            {
                AttachConsole(ATTACH_PARENT_PROCESS);
            }

            if (isVersion)
            {
                string ver = GetAppVersion();
                Console.WriteLine("PRM-PASS v" + ver);
                return 0;
            }

            string appDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            string desktopPy = Path.Combine(appDir, "desktop.py");
            string frontendHtml = Path.Combine(appDir, "frontend", "dist", "index.html");

            if (!File.Exists(desktopPy))
            {
                return Fail("未找到主程序文件：\n" + desktopPy, cliMode);
            }
            if (!File.Exists(frontendHtml))
            {
                return Fail(
                    "界面资源尚未构建，缺少：\n" + frontendHtml +
                    "\n\n请先在程序目录运行：npm.cmd --prefix frontend run build",
                    cliMode);
            }

            string pythonDir = FindPython312x64();
            if (pythonDir == null)
            {
                return Fail(
                    "需要 64 位 Python 3.12（含 pythonw.exe）才能启动 PRM-PASS。\n" +
                    "请安装 Python 3.12 x64，或通过环境变量 PRM_PASS_PYTHON 指定其安装目录。",
                    cliMode);
            }

            string exe = Path.Combine(pythonDir, isCheck ? "python.exe" : "pythonw.exe");
            string arguments = BuildArguments(desktopPy, args);

            var startInfo = new ProcessStartInfo
            {
                FileName = exe,
                Arguments = arguments,
                WorkingDirectory = appDir,
                UseShellExecute = false,
                CreateNoWindow = true,
            };

            if (isCheck)
            {
                startInfo.RedirectStandardOutput = true;
                startInfo.RedirectStandardError = true;
                startInfo.StandardOutputEncoding = Encoding.UTF8;
                startInfo.StandardErrorEncoding = Encoding.UTF8;
                try
                {
                    using (var proc = Process.Start(startInfo))
                    {
                        if (proc == null)
                        {
                            return Fail("无法启动 Python 进程检查环境。", true);
                        }
                        string stdout = proc.StandardOutput.ReadToEnd();
                        string stderr = proc.StandardError.ReadToEnd();
                        proc.WaitForExit();
                        if (!string.IsNullOrEmpty(stdout))
                        {
                            Console.Write(stdout);
                        }
                        if (!string.IsNullOrEmpty(stderr))
                        {
                            Console.Error.Write(stderr);
                        }
                        return proc.ExitCode;
                    }
                }
                catch (Exception ex)
                {
                    return Fail("执行自检失败：" + ex.Message, true);
                }
            }

            try
            {
                var proc = Process.Start(startInfo);
                if (proc == null)
                {
                    return Fail("无法启动 PRM-PASS 进程。", false);
                }
                if (proc.WaitForExit(350) && proc.ExitCode != 0)
                {
                    return Fail("PRM-PASS 启动异常退出（代码 " + proc.ExitCode + "），请查看目录内的 startup-error.txt。", false);
                }
                return 0;
            }
            catch (Exception ex)
            {
                return Fail("启动 PRM-PASS 失败：" + ex.Message, false);
            }
        }

        private static bool HasFlag(string[] args, string flag)
        {
            foreach (string arg in args)
            {
                if (string.Equals(arg, flag, StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            return false;
        }

        private static string GetAppVersion()
        {
            var attr = Attribute.GetCustomAttribute(
                Assembly.GetExecutingAssembly(),
                typeof(AssemblyInformationalVersionAttribute)) as AssemblyInformationalVersionAttribute;
            if (attr != null && !string.IsNullOrEmpty(attr.InformationalVersion))
            {
                return attr.InformationalVersion;
            }
            return Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
        }

        private static int Fail(string message, bool cliMode)
        {
            if (cliMode)
            {
                Console.Error.WriteLine(message);
            }
            else
            {
                MessageBox.Show(message, "PRM-PASS 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return 1;
        }

        private static string FindPython312x64()
        {
            var candidates = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            Action<string> addDir = dir =>
            {
                if (string.IsNullOrWhiteSpace(dir)) return;
                string full = dir.Trim().Trim('"');
                if (File.Exists(full))
                {
                    full = Path.GetDirectoryName(full);
                }
                if (!string.IsNullOrWhiteSpace(full) && Directory.Exists(full) && seen.Add(full))
                {
                    candidates.Add(full);
                }
            };

            addDir(Environment.GetEnvironmentVariable("PRM_PASS_PYTHON"));
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!string.IsNullOrEmpty(localApp))
            {
                addDir(Path.Combine(localApp, "Programs", "Python", "Python312"));
            }

            foreach (var hive in new[] { RegistryHive.CurrentUser, RegistryHive.LocalMachine })
            {
                try
                {
                    using (var baseKey = RegistryKey.OpenBaseKey(hive, RegistryView.Registry64))
                    using (var key = baseKey.OpenSubKey(@"SOFTWARE\Python\PythonCore\3.12\InstallPath"))
                    {
                        if (key != null)
                        {
                            addDir(key.GetValue("ExecutablePath") as string);
                            addDir(key.GetValue(null) as string);
                        }
                    }
                }
                catch
                {
                }
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            foreach (string entry in pathEnv.Split(';'))
            {
                if (!string.IsNullOrWhiteSpace(entry))
                {
                    addDir(entry);
                }
            }

            foreach (string dir in candidates)
            {
                if (IsValidPython312x64(dir))
                {
                    return dir;
                }
            }
            return null;
        }

        private static bool IsValidPython312x64(string dir)
        {
            string py = Path.Combine(dir, "python.exe");
            string pyw = Path.Combine(dir, "pythonw.exe");
            if (!File.Exists(py) || !File.Exists(pyw))
            {
                return false;
            }
            try
            {
                var info = new ProcessStartInfo
                {
                    FileName = py,
                    Arguments = "-c \"import sys, struct; sys.exit(0 if sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8 else 1)\"",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                };
                using (var proc = Process.Start(info))
                {
                    if (proc == null) return false;
                    proc.WaitForExit(5000);
                    return proc.HasExited && proc.ExitCode == 0;
                }
            }
            catch
            {
                return false;
            }
        }

        private static string BuildArguments(string scriptPath, string[] args)
        {
            var parts = new List<string>(args.Length + 1) { QuoteArgument(scriptPath) };
            foreach (string arg in args)
            {
                parts.Add(QuoteArgument(arg));
            }
            return string.Join(" ", parts);
        }

        private static string QuoteArgument(string arg)
        {
            if (string.IsNullOrEmpty(arg))
            {
                return "\"\"";
            }
            if (arg.IndexOfAny(new[] { ' ', '\t', '\n', '\v', '"' }) < 0)
            {
                return arg;
            }
            var sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            foreach (char c in arg)
            {
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0)
            {
                sb.Append('\\', backslashes * 2);
            }
            sb.Append('"');
            return sb.ToString();
        }
    }
}
