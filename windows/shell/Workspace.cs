using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Workspace : Form {
    static readonly string Origin=Product.IsolatedOnly?"http://127.0.0.1:18873/":"http://127.0.0.1:18766/";
    readonly string app=AppDomain.CurrentDomain.BaseDirectory;
    readonly string profile;
    readonly WebView2 page=new WebView2 {Dock=DockStyle.Fill};
    readonly NotifyIcon tray=new NotifyIcon();
    readonly System.Windows.Forms.Timer signal=new System.Windows.Forms.Timer {Interval=250};
    readonly EventWaitHandle activate;
    readonly UpgradePanel upgrades;
    bool closing,finished,ready;
    Workspace(string path,EventWaitHandle request) {
        profile=path;activate=request;Text=Product.IsolatedOnly?"知己 · 同步候选版":"知己";Width=1240;Height=840;MinimumSize=new Size(420,360);
        Icon=new Icon(Path.Combine(app,"Zhiji.ico")); Controls.Add(page);
        tray.Icon=Icon;tray.Text="知己";tray.Visible=true;
        var menu=new ContextMenuStrip();menu.Items.Add("打开知己",null,(s,e)=>Reveal());
        menu.Items.Add("软件更新",null,(s,e)=>ShowUpdates());menu.Items.Add("退出知己",null,(s,e)=>Close());
        tray.ContextMenuStrip=menu;tray.DoubleClick+=(s,e)=>Reveal();
        upgrades=new UpgradePanel(profile,BeginInstall);
        signal.Tick+=(s,e)=>{if(activate.WaitOne(0))Reveal();};signal.Start();
        Shown+=async(s,e)=>{try{await Service("start");await LoadPage();upgrades.Schedule();}catch(Exception ex){MessageBox.Show(ex.Message,"知己启动失败");finished=true;Close();}};
        FormClosing+=async(s,e)=>{if(finished)return;e.Cancel=true;if(closing)return;closing=true;
            try{if(await CanExit(false)){await Service("stop");finished=true;BeginInvoke(new Action(Close));}}
            catch(Exception ex){MessageBox.Show(ex.Message,"知己");}finally{closing=false;}};
        FormClosed+=(s,e)=>{signal.Dispose();tray.Dispose();upgrades.Dispose();};
    }
    void Reveal(){Show();if(WindowState==FormWindowState.Minimized)WindowState=FormWindowState.Normal;Activate();BringToFront();}
    void ShowUpdates(){Reveal();upgrades.ShowPanel(this);}
    async Task LoadPage(){
        var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(profile,"webview"));
        await page.EnsureCoreWebView2Async(env);var core=page.CoreWebView2;
        core.NavigationStarting+=(s,e)=>{if(e.Uri!=Origin && !e.Uri.StartsWith(Origin+"#",StringComparison.Ordinal))e.Cancel=true;};
        core.NewWindowRequested+=(s,e)=>{e.Handled=true;Uri target;
            if(e.IsUserInitiated && Uri.TryCreate(e.Uri,UriKind.Absolute,out target) && (target.Scheme=="https"||target.Scheme=="http"))
                Process.Start(new ProcessStartInfo(target.AbsoluteUri){UseShellExecute=true});};
        core.WebMessageReceived+=(s,e)=>{if(e.Source!=Origin)return;string msg=e.TryGetWebMessageAsString();
            if(msg=="updates")ShowUpdates();if(msg=="quit")Close();};
        core.NavigationCompleted+=(s,e)=>{ready=e.IsSuccess;};core.Navigate(Origin);
    }
    Task<int> Service(string action){
        return Task.Run(()=>{var psi=new ProcessStartInfo(Path.Combine(app,@"..\runtime\python.exe"),"-B \""+Path.Combine(app,"desktop.py")+"\" "+action+" --headless");
            psi.UseShellExecute=false;psi.CreateNoWindow=true;psi.RedirectStandardError=true;
            using(var proc=Process.Start(psi)){string err=proc.StandardError.ReadToEnd();proc.WaitForExit();if(action=="probe" && proc.ExitCode==3)return 3;if(proc.ExitCode!=0)throw new IOException("本地服务操作失败。"+err);return 0;}
        });
    }
    async Task<bool> CanExit(bool update){
        if(!ready || await page.ExecuteScriptAsync("window.zhijiDesktopDirty?.() ?? true")!="false"){
            MessageBox.Show("请先保存或放弃未提交的编辑，再退出或安装更新。","知己");Reveal();return false;}
        if(await Service("probe")==0)return true;
        string state=await page.ExecuteScriptAsync("window.zhijiDesktopTimer?.() ?? 'unknown'");
        
        if(update){MessageBox.Show("请先结束当前计时，并确认待办已保存。","稍后安装");return false;}
        if(state!="\"active\""){MessageBox.Show("后台计时中。请登录后结束计时，或双击托盘恢复窗口。");Hide();return false;}
        var choice=MessageBox.Show("是：继续计时并收起到托盘。\n否：结束本次计时，保留待办并退出。\n取消：返回知己。","正在计时",MessageBoxButtons.YesNoCancel);
        if(choice==DialogResult.Yes){Hide();return false;}
        if(choice!=DialogResult.No)return false;
        // ExecuteScriptAsync does not await arbitrary JS Promises. Signal completion through a separate request.
        await page.ExecuteScriptAsync("window.zhijiDesktopStop?.()");
        for(int i=0;i<40;i++){await Task.Delay(150);if(await page.ExecuteScriptAsync("window.zhijiDesktopTimer?.()")== "\"idle\"" && await Service("probe")==0)return true;}
        MessageBox.Show("计时结束尚未确认，请在待办中重试。");return false;
    }
    async Task BeginInstall(FileStream verified, Action<string> report){
        if(closing || !await CanExit(true))return;
        closing=true;page.Enabled=false;Exception failure=null;
        try{
            report("正在安全停止服务，准备备份");await Service("stop");
            string isolated=Environment.GetEnvironmentVariable("ZHIJI_N1_SANDBOX");
            string args=String.IsNullOrEmpty(isolated)?"--apply-update":"--isolated \""+isolated+"\" --apply-update";
            var psi=new ProcessStartInfo(verified.Name,args){UseShellExecute=false};
            using(var p=Process.Start(psi)){report("安装器正在备份、迁移并验证新版本");while(!p.HasExited){string file=Path.Combine(profile,"runtime","update-status.txt");try{if(File.Exists(file))report(File.ReadAllText(file));}catch(IOException){}await Task.Delay(200);}if(p.ExitCode!=0)throw new IOException("升级失败，请检查备份及日志后重试。");}
            report("安装成功，正在重新打开知己");
            string root=Path.GetFullPath(Path.Combine(app,@"..\..\.."));
            // Wait for this window to release its single-instance mutex before starting the new generation.
            Process.Start(new ProcessStartInfo(Path.Combine(root,"versions",File.ReadAllText(Path.Combine(root,"current.txt")).Trim(),"app","Zhiji.exe"),"--after "+Process.GetCurrentProcess().Id){UseShellExecute=false});
            finished=true;Close();
        }catch(Exception ex){failure=ex;}finally{page.Enabled=true;closing=false;}
        if(failure!=null){await Service("start");throw new IOException("安装未成功。"+failure.Message,failure);}
    }
    [STAThread] static int Main(string[] args){
        Application.EnableVisualStyles();string sb=Environment.GetEnvironmentVariable("ZHIJI_N1_SANDBOX");
        if(Product.IsolatedOnly && String.IsNullOrEmpty(sb)){var root=new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory).Parent.Parent.Parent; if(root.Name!="program" || !File.Exists(Path.Combine(root.FullName,"current.txt")))return 2;sb=root.Parent.FullName;Environment.SetEnvironmentVariable("ZHIJI_N1_SANDBOX",sb);}
        if(Product.IsolatedOnly)Environment.SetEnvironmentVariable("ZH_TEST_PORT","18873");
        string profile=String.IsNullOrEmpty(sb)?Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ZhijiKnowledgeHub","N1"):Path.Combine(sb,"profile");
        if(args.Length==2 && args[0]=="--after"){int pid;if(Int32.TryParse(args[1],out pid))try{using(var p=Process.GetProcessById(pid))p.WaitForExit(15000);}catch(ArgumentException){}}
        string key;using(var bytes=new MemoryStream(System.Text.Encoding.UTF8.GetBytes(profile.ToLowerInvariant())))key=Updater.Hash(bytes).Substring(0,24);
        bool first;using(var mutex=new Mutex(true,@"Local\ZhijiShell-"+key,out first))
        using(var evt=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\ZhijiActivate-"+key)){
            if(!first){evt.Set();return 0;}Application.Run(new Workspace(profile,evt));}
        return 0;
    }
}
