#!/usr/bin/env Rscript
script_file <- normalizePath(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value=TRUE)), mustWork=TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."), winslash="/", mustWork=TRUE)
.libPaths(c(file.path(project_dir, ".Rlib"), .libPaths()))
for (name in c("config.R", "proteomics.R", "runner.R", "graph_matrix.R", "graph_external_venn.R")) {
  source(file.path(project_dir, "R", name), encoding="UTF-8")
}
main <- function() {
  options <- parse_module_args(commandArgs(TRUE), required=c("kind","data","settings"),
    allowed=c("kind","data","settings","runs-dir"), usage="General reference-style plot")
  tracked <- c(options[["data"]], options[["settings"]], script_file,
               file.path(project_dir,"R",c("graph_matrix.R","graph_external_venn.R")))
  hashes <- unname(tools::md5sum(tracked))
  settings <- as.list(read_key_value_config(options[["settings"]], c("title","width_in","height_in","dpi","font_size")))
  for (key in c("width_in","height_in","dpi","font_size")) settings[[key]] <- as.numeric(settings[[key]])
  settings$width <- settings$width_in; settings$height <- settings$height_in
  tab <- utils::read.csv(options[["data"]], check.names=FALSE, fileEncoding="UTF-8-BOM", stringsAsFactors=FALSE, na.strings=character())
  kind <- options[["kind"]]
  run_dir <- choose_module_run_dir(options[["runs-dir"]], "general-plot")
  if (kind %in% c("generic_heatmap","generic_mean_heatmap")) {
    values <- t(as.matrix(tab[,-1,drop=FALSE]));storage.mode(values) <- "double"
    colnames(values) <- as.character(tab[[1]])
    settings$fit_cells <- TRUE
    heat <- gm_render_heatmap(values, settings, if(kind=="generic_heatmap") "heatmap_six" else "heatmap_mean", FALSE, FALSE)
    gm_save(list(gtable=heat$gtable), settings, run_dir)
    for (ext in c("png","pdf","svg")) file.rename(file.path(run_dir,paste0("graph.",ext)), file.path(run_dir,paste0("plot.",ext)))
  } else if (kind=="generic_venn") {
    counts <- stats::setNames(as.numeric(tab$value),tab$key)
    for (ext in c("png","pdf","svg")) draw_external_venn(file.path(run_dir,paste0("plot.",ext)), counts, settings, ext)
  } else {
    if (!kind %in% c("generic_scatter","generic_bar")) stop("Unsupported generic style")
    if (kind=="generic_scatter") {
      graph <- ggplot2::ggplot(tab,ggplot2::aes(x=x,y=y)) + ggplot2::geom_point(color="#4878D1",size=2.6,alpha=0.85)
      if (any(nzchar(tab$label))) graph <- graph + ggrepel::geom_text_repel(ggplot2::aes(label=label),seed=1,size=3, max.overlaps=20)
    } else {
      tab$index <- factor(seq_len(nrow(tab)), levels=seq_len(nrow(tab)))
      fills <- if (nrow(tab) == 3L) c("#90BFF9", "#F94040", "#FFE0E0") else "#90BFF9"
      tab$bar_label <- format(tab$y, trim = TRUE, scientific = FALSE)
      graph <- ggplot2::ggplot(tab, ggplot2::aes(x = index, y = y)) +
        ggplot2::geom_col(width = 0.64, fill = fills) +
        ggplot2::geom_text(ggplot2::aes(label = bar_label, vjust = ifelse(y < 0, 1.35, -0.35)),
                           family = "Arial", size = settings$font_size / ggplot2::.pt) +
        ggplot2::scale_x_discrete(labels = as.character(tab$x)) +
        ggplot2::scale_y_continuous(expand = ggplot2::expansion(mult =
          c(if (any(tab$y < 0)) .12 else 0, .13)))
    }
    graph <- graph + ggplot2::labs(title=settings$title,x=settings$x_column,y=settings$y_column)
    if (kind == "generic_bar") {
      graph <- graph + prism_bar_theme(settings$font_size)
    } else {
      graph <- graph + ggplot2::theme_classic(base_size=settings$font_size) +
        ggplot2::theme(plot.title=ggplot2::element_text(hjust=0.5,face="bold"))
    }
    for (ext in c("png","pdf","svg")) paper_save(filename=file.path(run_dir,paste0("plot.",ext)),plot=graph,
      width=settings$width_in,height=settings$height_in,units="in",dpi=settings$dpi)
  }
  assert_module_hashes(tracked,hashes,"General plotting input and style")
  write_module_manifest(run_dir,c("status","stage","renderer","r_version"),c("complete","generic_style",kind,as.character(getRversion())))
  cat("Run completed: ",run_dir,"\n",sep="")
}
main()
