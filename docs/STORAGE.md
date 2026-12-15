# 本地文件保存

## GitHub Pages 同步（2026-11-27，DEPLOY-002）

现行方案为本机编辑、公开内容快照发布，域名为 https://melatius.love/ 。公网 Pages 不运行 Python，也不能直接保存设置。双击 start-local.cmd 后在 http://127.0.0.1:8765/ 编辑并保存，原数据继续留在 data/site.json、assets/uploads 和 .local；建议定期下载完整 ZIP 并异地备份。博客评论仍仅保存在当前浏览器，不是共享评论。

准备同步时在项目根目录运行 `python server/export_public.py`。它只读取本机展示内容，生成 public/data/site.published.json 和 public/assets/published/ 内的引用附件；Updates／文章仅导出 published 状态，不读 .local、不复制无引用附件，不改原数据。快照中的资料、联系方式、News、展示内容及附件会公开，且会进入公开仓库历史。完整 ZIP 包含私有草稿，不能用来发布。

检查快照差异后，将代码和上述公开快照提交并推送到 main。GitHub Actions 构建探索模块，将 site.published.json 复制为部署产物内的 data/site.json，然后发布 public/。因此本机点击保存不会自动上线；每次要让域名网站更新，需重新导出、提交、推送并等待部署成功。原始 data/site.json、assets/uploads、.local 继续 Git 忽略。后文“仅空白模板／不上传”的描述为此前 FILE-001 范围，当前增加了用户明确授权的公开快照。

FILE-001，2026-11-04。只在电脑本地保存，不执行Git提交或上传GitHub。首次迁移必须从原浏览器、原来源地址读取旧内容；测试使用隔离样例，不会代替迁移真实资料。

## 画廊发布

在原浏览器打开本机 `http://127.0.0.1:8765/blog-gallery.html`。已有照片可点「导入旧相册」，从原浏览器复制到项目。数据存入 `data/site.json` 的 `blogGallery`，原图保存在 `.local/gallery-uploads/`，并随完整 ZIP 备份。导入相册和新建相册默认私有。

进入相册点「设为公开」，再执行 `python server/export_public.py --gallery-only`。它仅更新 `public/data/gallery.published.json` 和 `public/assets/gallery-published/`，现有首页、文章和资料快照独立。核对选中的相册和图片后，提交公开文件到 GitHub 并部署到阿里云 ECS。撤下相册也需重新导出和部署。已发布照片可能仍在 Git 历史或访客缓存中。

## 日常使用

双击项目根目录start-local.cmd，或运行 `python server/server.py --port 8765`。电脑编辑使用 `http://127.0.0.1:8765/`；保持服务运行。电脑需要Python 3.9+，不需要第三方包。普通静态预览服务不能写入文件，file://不再支持编辑。只看空白界面可运行 `python -m http.server 8770 --bind 127.0.0.1 --directory public`；它读取 public/data 中的模板，不会自动包含外侧的真实资料／附件。日常查看和编辑真实内容请使用文件服务，不要把普通静态服务开在项目根目录。

手机连接同一网络，用电脑当前IPv4地址访问8765端口。手机只读，读取电脑文件中的已保存内容；草稿、备份、写入接口只允许电脑回环地址使用。没有手机编辑、登录系统、云端同步或公网部署。网络／防火墙导致的手机访问问题需根据实际环境确认。

## 迁移旧浏览器内容

1. 在原来填写内容的浏览器打开原地址的设置页，默认 `http://127.0.0.1:8765/settings.html`。顶部“本地数据”会显示当前浏览器的个人资料、News和Updates数量；数量不符时先回原浏览器／原地址，不使用空白文件初始化。
2. 可先点击“下载浏览器备份”，得到含图片／附件编码的JSON。
3. 点击“备份并迁移至本地文件”。服务器先在.local/backups/migration-*中保留原始浏览器快照，再写文件。个人资料、About样式、News附件、Updates目标和草稿均保留。
4. 成功后页面刷新为文件模式，表单可保存；旧localStorage和两个IndexedDB不删除，但之后编辑不会写回它们。文件已初始化时，不会重复用旧浏览器数据覆盖。

原数据库名称为academic-homepage.profile.v1、academic-homepage.news.v1、academic-homepage.updates.v1。首次仅迁移当前来源中的记录；不自动合并其他端口或浏览器。旧内容为空时提供“使用空白文件开始”，操作前提示可能还有其他来源数据。

## 文件与附件

2026-11-05目录整理后，网页位于 public/，服务位于 server/。以下真实内容、附件和备份的物理位置没有变化，浏览器仍用原8765地址，既有JSON中的路径也不改写。public/data/只存可提交的空白模板和原卡牌默认配置。

| 路径 | 内容 |
| --- | --- |
| data/site.json | schemaVersion、revision、initialized、profileRevision、profile、news、updates、explore |
| assets/uploads/ | 公开展示所引用的图片／PDF／文件，文件名为内容哈希 |
| .local/drafts.json | Updates草稿，与公开updates列表分离 |
| .local/uploads/ | 草稿图片，仅本机API可读取 |
| .local/backups/ | 有效修改前的site／drafts快照；首次迁移另含browser-snapshot.json |
| .local/transaction.json | 保存事务日志，异常中断后启动时恢复 |

探索卡牌集合通过设置内探索广场管理，旧文件缺explore时读取public/data/explore-defaults.json；空数组表示用户已全部删除。编辑只改标题／介绍／图片，原目标固定，卡牌图片也纳入ZIP。默认示意图随源码保留，不拷进上传目录。

JSON附件结构为 `{name,path,type,size}`，正文不内嵌图片编码。前端适配层仍向现有组件提供Blob或data URL，保留已有表单与渲染接口。本地填写的数据、上传附件和备份均不纳入本次Git同步：data/site.json、assets/uploads/和.local被Git忽略。仓库只提供空白public/data/site.example.json和原卡牌默认配置，首次启动文件服务自动建立本地文件；静态预览缺少site.json时读取空白模板。以后若需公开内容，应单独决定范围。

照片≤1 MB、简历PDF≤2 MB、News／Updates图片≤5 MB、News文件≤10 MB，沿用现有约束。删除／更换后旧附件暂不清理，便于历史备份仍引用原内容；没有自动附件垃圾回收。

展示附件以内容哈希命名，使用浏览器私有HTTP缓存（最长一年），返回主页可复用相同照片；替换内容生成新URL，无需清空缓存。前端同页复用附件转换结果，失败可重试。资料JSON、API状态、HTML、草稿附件及备份仍为no-store，以项目文件为准；没有重新启用localStorage或IndexedDB保存业务内容。首次打开及清理浏览器缓存后仍需读取附件。

## 保存与备份

设置页“下载完整文件备份”生成ZIP，含当前公开内容、草稿和引用附件。每次修改前还会自动保留旧JSON；文件采用临时写入后原子替换，跨公开／草稿文件用事务日志保护。磁盘或网络错误不假报成功，表单保留输入；资料／记录版本冲突会明确拒绝旧页面覆盖。

自动备份在同一磁盘，不替代异地备份。建议定期下载ZIP并复制到其他位置。尚无一键恢复或导入备份界面；恢复可在停止服务、另存当前项目副本后，将完整ZIP中的data/site.json、assets/uploads和.local中的草稿／附件按原路径放回，再重启。仅恢复某次JSON快照时须同时恢复对应site和drafts，并保留它们引用的附件。

## 验证与范围

`python -m unittest discover -s tests -p test_storage.py -v`使用临时目录，覆盖迁移、文件、版本冲突、磁盘失败／日志恢复和HTTP边界。浏览器样例检查还覆盖原数据库保留、各表单保存、备份ZIP、跨浏览器及手机只读、断网后输入保留。真实浏览器的首次迁移状态仍须看设置页，手机硬件可达性与公网部署另行验收。
