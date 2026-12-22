# 网站内容保存

## 管理员查看存储空间（STORAGE-001）

使用管理员账号登录，打开「设置 → 存储空间管理」。打开页面或点击「刷新」时读取当前环境。页面顶部显示内容所在磁盘的总量、已用量、可用量及系统预留。可用量低于 10% 或 2 GB 时在页面内提醒。按 1024 换算单位，不发送站外通知。

- 网站内容按文件长度统计。各板块只计附件，正文和配置按实际 JSON 文件统一统计。包含已保存的草稿和私有相册，跨板块共用同一路径的文件仅计一次。画廊预览缓存、内容备份和社交头像单列。未计入系统、网站程序、账号库结构、运维备份及开发临时文件。
- 附件检查列出 ≥5 MB 的文件，以及当前内容和草稿均未引用的附件。两份清单可能重叠，不重复计入总量。历史备份可能仍需这些文件，页面不提供清理操作。
- 账号用量包括星球头像和启用统计后由登录账号首次写入的附件，含仍保留的未引用附件。账号数据库中的 upload_owners 表保存归属，去重文件沿用原归属。历史、本机未登录、已注销账号及归属记录失败的附件列为未归属。当前没有账号累计配额，保留各入口的单文件限制。
- GET `/api/auth/storage` 沿用账号管理的来源和会话校验，不允许本机默认编辑身份、访客或普通用户读取。数据不写入公开快照。本地与正式站互相独立。

## 正式站在线编辑（ONLINE-001）

melatius.love 使用服务器内容作为唯一正式版本。本机 8765 保留原文件与独立预览，修改本机资料不会同步到正式站。更新正式站代码时不再导出或提交本机内容。下方 GitHub Pages 及画廊快照流程仅适用于独立的静态副本。

管理员登录正式站后可修改基本信息、News、Updates、博客、相册、探索卡牌和课程笔记。保存公开内容即生效。文章及 Updates 的草稿、未分组照片和私有相册仅管理员可读取。新相册默认私有，公开后新增照片立即可见。已公开内容在外部缓存、旧静态副本、Git 历史及读者设备上的副本不随撤下消失。

首次切换时从 ECS 现有两个公开快照复制内容与附件，逐份核对 SHA-256。服务器数据位于 `/var/lib/melatius-accounts/content/`，其中 `data/site.json` 包含相册管理数据，绝不能把这个目录作为静态根目录。对外由服务筛选可见记录和附件。草稿及其附件分别保存在 `.local/drafts.json` 和 `.local/uploads/`，相册原图在 `.local/gallery-uploads/`，其他附件在 `assets/uploads/`。写入前保存上一版 JSON 至 `.local/backups/`，历史附件不自动清理。首次安装有 initial 备份。上述备份与原件在同一台机器上，建议另行做受保护的异地备份。恢复时先停止服务并保全整个目录，再恢复同一版本的两份 JSON 和被引用的附件。不可将备份上传 Git 或静态网站。

服务器支持上传 PDF、JPG 和 PNG 课程资料，单份 ≤50 MB。浏览器在上传 PDF 前尝试生成首页 WebP。失败时仍可使用 PDF.js 分段加载。Word 和 PowerPoint 需先导出 PDF。本机原有 Office 转换及 AI 插图仅在本机可用。

## 本机文件保存与历史静态流程

## GitHub Pages 同步（2026-11-27，DEPLOY-002）

此前静态方案为本机编辑、公开内容快照发布。公网 Pages 不运行 Python，也不能直接保存设置。双击 start-local.cmd 后在 http://127.0.0.1:8765/ 编辑并保存，原数据继续留在 data/site.json、assets/uploads 和 .local；建议定期下载完整 ZIP 并异地备份。博客评论仍仅保存在当前浏览器，不是共享评论。

准备同步时在项目根目录运行 `python server/export_public.py`。它只读取本机展示内容，生成 public/data/site.published.json 和 public/assets/published/ 内的引用附件；Updates／文章仅导出 published 状态，不读 .local、不复制无引用附件，不改原数据。快照中的资料、联系方式、News、展示内容及附件会公开，且会进入公开仓库历史。完整 ZIP 包含私有草稿，不能用来发布。

检查快照差异后，将代码和上述公开快照提交并推送到 main。GitHub Actions 构建探索模块，将 site.published.json 复制为部署产物内的 data/site.json，然后发布 public/。因此本机点击保存不会自动上线；独立静态副本按需重新导出和部署。原始 data/site.json、assets/uploads、.local 继续 Git 忽略。后文“仅空白模板／不上传”的描述为此前 FILE-001 范围，当前增加了用户明确授权的公开快照。

FILE-001，2026-11-04。只在电脑本地保存，不执行Git提交或上传GitHub。首次迁移必须从原浏览器、原来源地址读取旧内容；测试使用隔离样例，不会代替迁移真实资料。

## 画廊发布

本机文件服务与正式站服务使用现有 Pillow 依赖按需生成长边不超过 768 像素的 WebP，缓存位于各自内容目录的 `.local/gallery-previews/`，可以由原图重新生成。需要给运行 Python 服务的解释器安装 Pillow，版本范围见 `server/requirements-export.txt`。画廊单张 JPG、PNG 或 WebP 上限为 30 MB（30 × 1024 × 1024 字节）。缺少依赖或预览失败时保留可点击的占位，浏览器只在打开大图后请求原图。正式站仍按同一相册的可见权限提供原图与预览。

在原浏览器打开本机 `http://127.0.0.1:8765/blog-gallery.html`。已有照片可点「导入旧相册」，从原浏览器复制到项目。数据存入 `data/site.json` 的 `blogGallery`，原图保存在 `.local/gallery-uploads/`，并随完整 ZIP 备份。导入相册和新建相册默认私有。

在本机先安装导出依赖 `python -m pip install -r server/requirements-export.txt`，随后进入相册点「设为公开」，再执行 `python server/export_public.py --gallery-only`。导出同时生成长边不超过 768 像素的 WebP 缩略图，保留原图；首次安装依赖只需执行一次。它仅更新 `public/data/gallery.published.json` 和 `public/assets/gallery-published/`，现有首页、文章和资料快照独立。核对选中的相册和图片后，仅在用户明确需要更新独立静态副本时提交到 GitHub。撤下相册也需重新导出和部署。已发布照片可能仍在 Git 历史或访客缓存中。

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

## 课程科目与封面

删除科目时校验同一目录的版本、科目编号和学期。新增科目直接移除记录，示例另将固定编号记入 `courseNotes.deletedSamples`，防止静态示例在重载或导出后重新出现。历史备份和上传文件不做物理清理。

本地生成器沿用 `figure`、`color` 和 `variant`，新增可选的 `lineArt`。其中 `overlay` 为空串或图案编号，`density` 为 1 至 3 的整数，`angle` 为 −180 至 180 的整数角度。未指定该对象时保留已有参数，旧书封按原规则绘制。无需保存 SVG 源码或图片附件。

`data/site.json` 的 `courseNotes` 保存目录版本 `revision` 和已变更或新增的科目 `courses`。示例用固定编号覆盖，新增编号由服务端分配。标题最多 32 字，英文名最多 100 字。保存校验目录版本，冲突时保留表单。自定义线稿只存样式参数，AI 插图保存为不超过 5 MB 的 WebP，引用 `assets/uploads/` 并纳入完整 ZIP 和手动公开快照。提示词不写入站点或快照。科目更名后不再沿用与其名称不匹配的示例正文。

课程概述 `overview` 和资料清单 `materials` 是每门课的可选纯文本字段，各最多 5000 字符。概述保留换行，清单按非空行展示。没有字段的旧记录显示空态，编辑书封时省略字段会保留原文，明确保存空字符串可清空。两项随课程进入备份和手动导出的公开快照。

## 课程文件与预览

在本机登录管理员账号，进入对应课程，点击「添加资料」选择文件并填写展示名称。已有文字条目可直接点「关联文件」。每次添加一份，单个原件上限 50 MB，支持 PDF、JPG／JPEG、PNG、DOC／DOCX 和 PPT／PPTX。请只上传可信且允许读者下载的资料。原件会保留批注、修订和文件属性等信息。

`courseNotes.courses[].files` 保存编号、展示名称、原件 `file` 和可选的 `preview`。同名文字行与文件合并展示一次，其他文件按添加顺序排列。修改文字清单不会删除附件。移除文件需要确认，原文字行仍在，历史备份和本机附件不物理删除。添加和移除沿用课程版本检查和本机管理员校验。

图片直接读取原件。本机 PDF 使用原件。Word、PowerPoint 在添加时通过本地 LibreOffice（PATH 中的 soffice）或 Windows 桌面版 Office 生成 PDF 预览。转换超时、失败或预览超过 100 MB 时不保存该条目。浏览器使用随站点保存的 PDF.js 5.6.205，文件和许可在 `public/assets/js/pdfjs-5.6.205/`。PDF 高清页以画布显示，动画、嵌入媒体和文档交互需下载后查看。

公开导出使用 `python -m pip install -r server/requirements-export.txt` 安装的 Pillow 和 pypdfium2 为 PDF 或 Office 预览生成第一张 WebP，宽度不超过 1600 像素，高度不超过 2400 像素。仅公开快照带 `firstPage.path` 和 `firstPage.pages`。打开先显示第一页，翻页或放大超过 125% 后使用 PDF.js 分段读取。首图无法生成或载入时直接使用 PDF.js。原件和下载路径不变。

发布时先核对课程附件的公开范围，再按本站流程运行 `python server/export_public.py`。检查 `public/data/site.published.json`、`public/assets/published/` 中的原件和预览，连同课程前端和 PDF.js 目录一起部署。Office 原件使用 .bin 保存，下载按钮按原文件名恢复扩展名。读者无需安装 Office。生产站点用同源静态资源即可预览和下载，仍仅允许本机管理员上传。移除公开资料后需重新导出并部署，已下载的副本无法撤回。
