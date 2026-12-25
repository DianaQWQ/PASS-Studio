using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;
using System.Reflection;
[assembly: AssemblyTitle("DIA-NN PASS")]
[assembly: AssemblyVersion("0.4.13.0")]
class Launch {
 [STAThread] static int Main(string[] args){
    try{
      string here=AppDomain.CurrentDomain.BaseDirectory;
      string py=Path.Combine(here,"python312","pythonw.exe");
      if(!File.Exists(py)){
        string runtime=Environment.GetEnvironmentVariable("PASS_PYTHON_DIR");
        if(!String.IsNullOrWhiteSpace(runtime))py=Path.Combine(runtime,"pythonw.exe");
      }
      if(!File.Exists(py))throw new FileNotFoundException("未找到 Python 3.12 运行环境，请完整解压便携包。");
      string options="-X utf8 \""+Path.Combine(here,"desktop.py")+"\"";
      int port;
      if(args.Length==2 && args[0]=="--test-port" && int.TryParse(args[1],out port) && port>=1024 && port<=65535)options+=" --test-port "+port;
      ProcessStartInfo start=new ProcessStartInfo(py,options);
      start.WorkingDirectory=here;start.CreateNoWindow=true;start.UseShellExecute=false;
      using(Process p=Process.Start(start)){p.WaitForExit();return p.ExitCode;}
    }catch(Exception e){MessageBox.Show(e.Message,"DIA-NN PASS",MessageBoxButtons.OK,MessageBoxIcon.Error);return 1;}
 }
}
