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
        bool candidate=Payload.IsolatedOnly && args.Length==0;
        if(candidate){
            string folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ZhijiSyncCandidate-"+Payload.Version);
            if(MessageBox.Show("安装知己同步候选版至 "+folder+"？仅用于合成资料测试。","知己 · 同步候选版",MessageBoxButtons.OKCancel)!=DialogResult.OK)return 2;
            args=new[]{"--isolated",folder};
            test=true;
        }
        if(Payload.IsolatedOnly && !test)return 2;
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
            if(!remove){
                string key=@"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
                string machine=key.Replace(@"SOFTWARE\",@"SOFTWARE\WOW6432Node\");
                object installed=Microsoft.Win32.Registry.GetValue(@"HKEY_LOCAL_MACHINE\"+machine,"pv",null);
                object user=Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\"+key,"pv",null);
                Version runtime;bool available=Version.TryParse(Convert.ToString(installed),out runtime)&&runtime.Major>0;
                if(!available && !(Version.TryParse(Convert.ToString(user),out runtime)&&runtime.Major>0))
                    throw new InvalidOperationException("请先安装 Microsoft Edge WebView2 Evergreen Runtime x64。离线电脑可使用微软 Evergreen Standalone Installer，再重新打开知己安装器。");
            }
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
            if(candidate)Process.Start(new ProcessStartInfo(Path.Combine(args[1],"program","launch.vbs")){UseShellExecute=true});
            if(!test){
                const string key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ZhijiKnowledgeHubN1";
                if(remove)Microsoft.Win32.Registry.CurrentUser.DeleteSubKeyTree(key,false);
                else {
                    string tools=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"ZhijiKnowledgeHub\N1\updates\maintenance");
                    Directory.CreateDirectory(tools);
                    string dest=Path.Combine(tools,"Zhiji-Maintenance.exe");
                    string self=Assembly.GetExecutingAssembly().Location;
                    if(!String.Equals(dest,self,StringComparison.OrdinalIgnoreCase))File.Copy(self,dest,true);
                    using(var entry=Microsoft.Win32.Registry.CurrentUser.CreateSubKey(key)){
                        entry.SetValue("DisplayName","知己");entry.SetValue("DisplayVersion",File.ReadAllText(Path.Combine(bundle,@"app\version.txt")).Trim());
                        entry.SetValue("UninstallString","\""+dest+"\" --uninstall");
                        entry.SetValue("DisplayIcon",Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"Programs\Zhiji-N1\Zhiji.ico"));
                    }
                }
            }
            if(!test && !update) MessageBox.Show(remove?"卸载完成，个人资料已保留。":"安装完成。双击桌面「知己」开始使用。","知己 N1");
            return 0;
        } catch(Exception ex) {
            if(test && !candidate) Console.Error.WriteLine(ex.Message); else MessageBox.Show(ex.Message,"知己安装失败");
            return 1;
        } finally {
            // Only remove the random temporary directory just created by this process.
            if(Directory.Exists(tmp) && Path.GetDirectoryName(tmp).TrimEnd('\\')==Path.GetTempPath().TrimEnd('\\'))
                try {Directory.Delete(tmp,true);} catch(IOException) {}
        }
    }
}
