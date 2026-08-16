package com.yizhaoqi.smartpai.repository;

import com.yizhaoqi.smartpai.model.DocumentVector;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

public interface DocumentVectorRepository extends JpaRepository<DocumentVector, Long> {
    List<DocumentVector> findByFileMd5(String fileMd5); // 查询某文件的所有分块

    /** 按物理页回查已解析的原文分块（用于历史引用的证据片段补全） */
    List<DocumentVector> findByFileMd5AndPageNoOrderByChunkIdAsc(String fileMd5, Integer pageNo);

    /** 按物理页和块类型回查原文，优先匹配表格/段落引用 */
    List<DocumentVector> findByFileMd5AndPageNoAndBlockTypeOrderByChunkIdAsc(
            String fileMd5, Integer pageNo, String blockType);

    /** 分页拉取某文件分块（阶段5 平台层：ChunkPageLoader 分页，避免大文件一次性加载） */
    Page<DocumentVector> findByFileMd5(String fileMd5, Pageable pageable);

    /** 某文件分块总数（分页遍历用） */
    long countByFileMd5(String fileMd5);
    
    /**
     * 删除指定文件MD5的所有文档向量记录
     * 
     * @param fileMd5 文件MD5
     */
    @Transactional
    @Modifying
    @Query(value = "DELETE FROM document_vectors WHERE file_md5 = ?1", nativeQuery = true)
    void deleteByFileMd5(String fileMd5);
}
