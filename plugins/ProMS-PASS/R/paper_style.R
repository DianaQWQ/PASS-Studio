# Shared presentation-only style. Input tables, tests, selections stay untouched.
paper_active <- function() identical(Sys.getenv('PROMS_FIG_PAPER_STYLE'), '论文统一')
paper_number <- function(role, default) {
  value <- suppressWarnings(as.numeric(Sys.getenv(paste0('PROMS_FIG_',toupper(role)))))
  if (length(value)!=1L || !is.finite(value)) default else value
}
paper_family <- function() if (paper_active()) Sys.getenv('PROMS_FIG_PAPER_FONT','Arial') else 'sans'
paper_plot <- function(plot) {
  if (!paper_active()) return(plot)
  family <- paper_family()
  plot <- plot + ggplot2::theme(
    text=ggplot2::element_text(family=family,colour='#222222'),
    plot.title=ggplot2::element_text(size=paper_number('title_size',10.8),face='bold',hjust=.5),
    axis.title=ggplot2::element_text(size=paper_number('axis_size',9)),
    axis.text=ggplot2::element_text(size=paper_number('tick_size',8.1),face='plain'),
    legend.title=ggplot2::element_text(size=paper_number('legend_size',8.1)),
    legend.text=ggplot2::element_text(size=paper_number('legend_size',8.1)),
    strip.text=ggplot2::element_text(size=paper_number('label_size',8.1)),
    panel.background=ggplot2::element_rect(fill='white'),
    plot.background=ggplot2::element_rect(fill='white',colour=NA),
    panel.grid.minor=ggplot2::element_blank(),
    panel.grid.major=ggplot2::element_line(colour='#ebebeb',linewidth=.2),
    axis.ticks=ggplot2::element_line(linewidth=paper_number('paper_line_width',.6)/2.845),
    axis.line=ggplot2::element_line(linewidth=paper_number('paper_line_width',.6)/2.845))
  for (i in seq_along(plot$layers)) {
    if (inherits(plot$layers[[i]]$geom,c('GeomText','GeomTextRepel','GeomLabel','GeomLabelRepel'))) {
      plot$layers[[i]]$aes_params$family <- family
      plot$layers[[i]]$aes_params$size <- paper_number('label_size',8.1)/2.845
    }
  }
  plot
}

paper_save <- function(filename, plot, ..., device=NULL) {
  plot <- paper_plot(plot)
  extension <- tolower(tools::file_ext(filename))
  if (extension=='pdf') device <- grDevices::cairo_pdf
  if (extension=='svg') device <- grDevices::svg
  if (is.null(device)) ggplot2::ggsave(filename=filename,plot=plot,...) else
    ggplot2::ggsave(filename=filename,plot=plot,device=device,...)
}

paper_grob <- function(grob, role="label") {
  if (!paper_active()) return(grob)
  if (inherits(grob,'text')) {
    grob$gp$fontfamily <- paper_family()
    grob$gp$fontsize <- paper_number(paste0(role,'_size'),8.1)
  }
  if (!is.null(grob$grobs)) {
    for (i in seq_along(grob$grobs)) {
      name <- if (!is.null(grob$layout)) grob$layout$name[[i]] else ''
      child_role <- if (name=='main') 'title' else if (name %in% c('row_names','col_names')) 'tick' else if (grepl('legend',name)) 'legend' else role
      grob$grobs[[i]] <- paper_grob(grob$grobs[[i]],child_role)
    }
  }
  if (!is.null(grob$children)) grob$children <- do.call(grid::gList,lapply(grob$children,paper_grob,role=role))
  grob
}
