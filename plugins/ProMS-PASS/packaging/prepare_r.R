#!/usr/bin/env Rscript
# Isolated, pinned Windows binary library; no user library or package installer at runtime.
args <- commandArgs(TRUE)
stopifnot(length(args) %in% c(3L,4L))
lib <- normalizePath(args[1], winslash="/", mustWork=FALSE)
cache <- normalizePath(args[2], winslash="/", mustWork=FALSE)
sources <- normalizePath(args[3], winslash="/", mustWork=FALSE)
for (p in c(lib,cache,sources)) dir.create(p,recursive=TRUE,showWarnings=FALSE)
.libPaths(c(lib,.Library))
repos <- "https://cloud.r-project.org"
invisible(Sys.setlocale("LC_CTYPE", ".UTF-8"))
needed <- c("readxl","writexl","ggplot2","ggrepel","pheatmap","gtable")
locked <- length(args)==4L
if (locked) {
  expected <- read.csv(args[4],stringsAsFactors=FALSE)
  packages <- expected$Package
  paths <- file.path(cache,paste0(packages,"_",expected$Version,".zip"))
  stopifnot(all(file.exists(paths)))
} else {
  available <- available.packages(repos=repos,type="win.binary")
  deps <- tools::package_dependencies(needed,db=available,which=c("Depends","Imports","LinkingTo"),recursive=TRUE)
  packages <- sort(unique(c(needed,unlist(deps))))
  packages <- packages[packages %in% rownames(available)]
  paths <- file.path(cache,paste0(packages,"_",available[packages,"Version"],".zip"))
  missing <- !file.exists(paths)
  if (any(missing)) download.packages(packages[missing],destdir=cache,repos=repos,type="win.binary",available=available)
}
downloaded <- cbind(packages,paths)
install.packages(downloaded[,2],lib=lib,repos=NULL,type="win.binary")
stopifnot(all(vapply(needed,requireNamespace,logical(1),quietly=TRUE)))
exports <- getNamespaceExports("writexl")
stopifnot(all(c("xl_sheet","xl_col_spec") %in% exports))
# Check the actual interfaces used by the scientific code, including UTF-8 text.
example <- data.frame(id=c("\u5408\u6210\u4e00","two"),value=c(1.25,2.5))
test <- tempfile(fileext=".xlsx")
sheet <- writexl::xl_sheet(example,cols=writexl::xl_col_spec("id",width=25))
writexl::write_xlsx(list(Check=sheet),test)
stopifnot(identical(as.character(readxl::read_xlsx(test)$id),example$id))
unlink(test)
installed <- installed.packages(lib.loc=lib)
if (locked) stopifnot(identical(unname(installed[packages,"Version"]),expected$Version))
write.csv(installed[,c("Package","Version","License","Built"),drop=FALSE],file.path(cache,"installed-packages.csv"),row.names=FALSE,fileEncoding="UTF-8")
# Carry matching source archives to comply with redistribution obligations.
if (!locked) {
source_available <- available.packages(repos=repos,type="source")
for (p in rownames(installed)) {
  v <- installed[p,"Version"]
  url <- if (p %in% rownames(source_available) && source_available[p,"Version"]==v) {
    paste0(repos,"/src/contrib/",p,"_",v,".tar.gz")
  } else paste0(repos,"/src/contrib/Archive/",p,"/",p,"_",v,".tar.gz")
  download.file(url,file.path(sources,paste0(p,"_",v,".tar.gz")),mode="wb",quiet=TRUE)
}
}
cat("R ",as.character(getRversion()),"; writexl ",as.character(packageVersion("writexl")),"; xl_sheet/xl_col_spec round-trip passed; ",nrow(installed)," packages\n",sep="")
