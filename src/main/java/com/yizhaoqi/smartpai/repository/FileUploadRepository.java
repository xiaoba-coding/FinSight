package com.yizhaoqi.smartpai.repository;

import com.yizhaoqi.smartpai.model.FileUpload;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Optional;
import java.util.Set;

@Repository
public interface FileUploadRepository extends JpaRepository<FileUpload, Long> {
    Optional<FileUpload> findByFileMd5(String fileMd5);
    
    Optional<FileUpload> findByFileMd5AndUserId(String fileMd5, String userId);
    
    Optional<FileUpload> findByFileNameAndIsPublicTrue(String fileName);
    
    long countByFileMd5(String fileMd5);
    
    void deleteByFileMd5(String fileMd5);
    
    void deleteByFileMd5AndUserId(String fileMd5, String userId);
    
    /**
     * 查询用户自己的文件和公开文件
     */
    List<FileUpload> findByUserIdOrIsPublicTrue(String userId);
    
    /**
     * 查询用户可访问的所有文件（考虑层级标签权限）
     * 包括：1. 用户自己上传的文件
     *      2. 公开的文件
     *      3. 用户所属组织的文件（包含层级关系）
     *
     * @param userId 用户ID
     * @param orgTagList 用户有效的组织标签列表（包含层级结构）
     * @return 用户可访问的文件列表
     */
    @Query("SELECT f FROM FileUpload f WHERE f.userId = :userId OR f.isPublic = true OR (f.orgTag IN :orgTagList AND f.isPublic = false)")
    List<FileUpload> findAccessibleFilesWithTags(@Param("userId") String userId, @Param("orgTagList") List<String> orgTagList);
    
    /**
     * 查询用户可访问的所有文件（原始方法，保留向后兼容性）
     * 
     * @param userId 用户ID
     * @param orgTagList 用户所属的组织标签列表（逗号分隔）
     * @return 用户可访问的文件列表
     */
    @Query("SELECT f FROM FileUpload f WHERE f.userId = :userId OR f.isPublic = true OR (f.orgTag IN :orgTagList AND f.isPublic = false)")
    List<FileUpload> findAccessibleFiles(@Param("userId") String userId, @Param("orgTagList") List<String> orgTagList);
    
    /**
     * 查询用户自己上传的所有文件
     * 
     * @param userId 用户ID
     * @return 用户上传的文件列表
     */
    List<FileUpload> findByUserId(String userId);

    List<FileUpload> findByFileMd5In(List<String> md5List);

    /**
     * 局部更新解析状态（Kafka 异步链路回写）
     *
     * 只更新 parse_status/error_msg/chunk_count/table_chunks/total_pages 五列，
     * 不触碰 status/mergedAt 等上传态字段（避免与 merge 事务的 status 写竞争覆盖）。
     * errorMsg 语义：null=清空（parsing/success 时），非 null=失败信息（failed 时）。
     *
     * @return 更新的行数（记录不存在时为 0，幂等无害）
     */
    @Transactional
    @Modifying
    @Query("UPDATE FileUpload f SET f.parseStatus = :parseStatus, f.errorMsg = :errorMsg, " +
            "f.chunkCount = COALESCE(:chunkCount, f.chunkCount), " +
            "f.tableChunks = COALESCE(:tableChunks, f.tableChunks), " +
            "f.totalPages = COALESCE(:totalPages, f.totalPages) " +
            "WHERE f.fileMd5 = :fileMd5 AND f.userId = :userId")
    int updateParseStatus(@Param("fileMd5") String fileMd5,
                          @Param("userId") String userId,
                          @Param("parseStatus") String parseStatus,
                          @Param("errorMsg") String errorMsg,
                          @Param("chunkCount") Integer chunkCount,
                          @Param("tableChunks") Integer tableChunks,
                          @Param("totalPages") Integer totalPages);
}
