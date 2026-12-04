using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Windows.Forms;
using System.Security.Cryptography;

class Setup {
    [STAThread] static int Main(string[] args) {
        bool test = args.Length >= 2 && args[0] == "--isolated";
        if(Payload.IsolatedOnly && !test){MessageBox.Show("此验收包仅允许隔离安装。");return 2;}
        bool update=Array.IndexOf(args,"--apply-update")>=0;
        bool remove = Array.IndexOf(args,"--uninstall") >= 0;
        string tmp = Path.Combine(Path.GetTempPath(),"ZhijiSetup-"+Guid.NewGuid().ToString("N"));
        try {
            if (!update && !test && !remove && File.Exists(Path.Combine(Environment.GetFolderPath(
                Environment.SpecialFolder.LocalApplicationData),@"Programs\Zhiji-N1\zhiji-install.json"))) {
                var choice=MessageBox.Show("检测到已有知己 N1。\n「是」更新程序，「否」卸载程序，「取消」退出。\n个人资料将保留。",
                    "维护知己 N1",MessageBoxButtons.YesNoCancel);
                if(choice==DialogResult.Cancel) return 2;
                remove=choice==DialogResult.No;
            }
            if (!update && !test && MessageBox.Show(remove ? "卸载知己 N1 程序？笔记、附件与备份将保留。请先停止知己 N1。" :
                "安装知己 N1 到当前用户目录？已有 N1 请先停止。将创建独立桌面入口。", "知己 N1",
                MessageBoxButtons.OKCancel) != DialogResult.OK) return 2;
            Directory.CreateDirectory(tmp);
            string zip = Path.Combine(tmp,"payload.zip"), bundle=Path.Combine(tmp,"bundle");
            using(var source=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
            using(var target=File.Create(zip)) source.CopyTo(target);
            using(var hash=SHA256.Create())
            using(var data=File.OpenRead(zip)) {
                if(BitConverter.ToString(hash.ComputeHash(data)).Replace("-","")!=Payload.Hash)
                    throw new InvalidDataException("安装资源校验失败");
            }
            ZipFile.ExtractToDirectory(zip,bundle);
            var psi=new ProcessStartInfo(Path.Combine(bundle,@"runtime\python.exe"),
                "-B \""+Path.Combine(bundle,@"app\provision.py")+"\""+(remove?" --remove":""));
            psi.WorkingDirectory=bundle;
            psi.UseShellExecute=false; psi.CreateNoWindow=true;
            psi.RedirectStandardError=true;
            psi.EnvironmentVariables.Remove("PYTHONPATH");
            psi.EnvironmentVariables.Remove("ZHIJI_N1_SANDBOX");
            if(test) psi.EnvironmentVariables["ZHIJI_N1_SANDBOX"]=Path.GetFullPath(args[1]);
            using(var child=Process.Start(psi)){
                string err=child.StandardError.ReadToEnd();
                child.WaitForExit();
                if(child.ExitCode!=0) throw new Exception(err);
            }
            if(!test && !update) MessageBox.Show(remove?"卸载完成，个人资料已保留。":"安装完成。双击桌面「知己」开始使用。","知己 N1");
            return 0;
        } catch(Exception ex) {
            if(test) Console.Error.WriteLine(ex.Message); else MessageBox.Show(ex.Message,"知己安装失败");
            return 1;
        } finally {
            // Only remove the random temporary directory just created by this process.
            if(Directory.Exists(tmp) && Path.GetDirectoryName(tmp).TrimEnd('\\')==Path.GetTempPath().TrimEnd('\\'))
                try {Directory.Delete(tmp,true);} catch(IOException) {}
        }
    }
}
