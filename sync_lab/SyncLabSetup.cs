using System;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

internal static class SyncLabSetup {
    static string Digest(string path) {
        using (var s=File.OpenRead(path))
        using (var h=SHA256.Create()) return BitConverter.ToString(h.ComputeHash(s)).Replace("-","");
    }
    [STAThread]
    static int Main(string[] args) {
        string stage=null;
        try {
            bool verify=args.Length==1 && args[0]=="--verify";
            if (args.Length!=0 && !verify) return 2;
            var root=verify ? Path.Combine(Path.GetTempPath(),"zh-sync-setup-"+Guid.NewGuid().ToString("N")) :
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","ZhijiSyncLab001");
            if (!verify && MessageBox.Show("安装独立同步测试工具至 "+root+"？","知己 · 同步测试",MessageBoxButtons.OKCancel)!=DialogResult.OK) return 0;
            Directory.CreateDirectory(root);
            var dest=Path.Combine(root,"ZhijiSyncLab.exe");
            stage=Path.Combine(root,Guid.NewGuid().ToString("N")+".tmp");
            var assembly=Assembly.GetExecutingAssembly();
            using(var payload=assembly.GetManifestResourceStream("candidate"))
            using(var output=new FileStream(stage,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {payload.CopyTo(output);output.Flush(true);}
            string expected;
            using(var reader=new StreamReader(assembly.GetManifestResourceStream("digest"))) expected=reader.ReadToEnd().Trim();
            if(!String.Equals(Digest(stage),expected,StringComparison.OrdinalIgnoreCase)) throw new IOException("候选程序摘要不一致");
            if(File.Exists(dest)) {
                if(!String.Equals(Digest(dest),expected,StringComparison.OrdinalIgnoreCase)) throw new IOException("该目录存在不同程序，请保留原文件并使用便携候选版。");
            } else File.Move(stage,dest);
            if(verify) {File.Delete(dest);Directory.Delete(root);return 0;}
            if(MessageBox.Show("已安装至 "+dest+"。现在打开？","知己 · 同步测试",MessageBoxButtons.YesNo)==DialogResult.Yes) System.Diagnostics.Process.Start(dest);
            return 0;
        } catch(Exception e) {if(args.Length==0)MessageBox.Show(e.Message,"知己 · 安装未完成");return 1;}
        finally {if(stage!=null && File.Exists(stage))File.Delete(stage);}
    }
}
